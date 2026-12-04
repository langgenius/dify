"""Read-only tenant resource inventory for Dify Builder cognition/grounding.

One entry point -- list_tenant_resources -- returns the tenant's configured
models and datasets and every INSTALLED tool, normalized to id+label. A tool
is listed whether or not it is authorized; its ``readiness`` is metadata
readiness: whether a builtin credential row visible to the acting member
exists (or none is needed). Native API authorization remains unverified from
public bundles and is reported with an explicit note. Verified installed action schemas are eligible for Builder
planning, binding and generation even when setup is missing. Readiness is
computed from credential-row metadata only
(provider id, owner, visibility) -- never credential values, decryption,
OAuth refresh, validation or invocation. It is not live credential
validation, does not pin a ``credential_id``, and grants no runtime
authorization: native runtime credential selection and authorization still
decide whether the tool actually runs. Source unavailability is retained
separately from a successfully empty catalogue; neither installed metadata nor
configuration proves runtime health or a supplier lifecycle state.
"""

import logging
from dataclasses import dataclass, field
from enum import Enum, StrEnum
from typing import Any

from pydantic import JsonValue
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from configs import dify_config
from core.workflow.generator.tool_catalogue import (
    ToolCatalogueEntry,
    build_tool_catalogue,
    format_tool_builder_context,
    tool_capability_text,
    tool_entry_identifier,
)
from extensions.ext_application_services import application_services
from extensions.ext_database import db
from graphon.model_runtime.entities.model_entities import ModelPropertyKey
from models.account import Account, AccountStatus, TenantAccountJoin
from models.dataset import Dataset, DatasetPermission, Document
from models.model import Tag, TagBinding
from models.provider_ids import ToolProviderID
from runtime_contracts.builder.execution import canonical_digest
from services.dify_builder import trace_diagnostics as diagnostics
from services.dify_builder.api_tool_output_context import format_selected_plugin_tool_output_context
from services.entities.model_provider_entities import ProviderWithModelsResponse
from services.model_provider.service import ModelProviderService


class OutputSchemaState(StrEnum):
    UNKNOWN = "unknown"
    ABSENT = "absent"
    DECLARED = "declared"


logger = logging.getLogger(__name__)


# Appended to a missing_config tool's meta so the recommendation says why.
SETUP_REQUIRED_NOTE = "requires setup: authorize this tool's credentials in the workspace before it can run"
AUTHORIZATION_UNVERIFIED_NOTE = "requires setup: authorization could not be verified"


@dataclass(frozen=True)
class ResourceRef:
    id: str
    label: str
    meta: str = ""
    readiness: str = "ready"
    # Public resource description; tools also supply provider capability text
    # used to rank them against a request.
    description: str = ""
    capability: str = ""
    # Verified public declaration facts, for draft annotation/native selection.
    needs_credentials: bool = False
    plugin_id: str = ""
    # Internal Agent planning allowlist; no Soul prompt/defaults or credentials.
    agent_contract: dict[str, JsonValue] | None = None
    # Exact public identity fields, never inferred by splitting display labels.
    binding: dict[str, JsonValue] = field(default_factory=dict)
    availability: dict[str, str] = field(default_factory=dict)
    # Public declaration digest detects schema drift without carrying secrets.
    declaration_digest: str = ""
    # None means this source supplied no action parameter schema.
    parameter_contract: list[dict[str, JsonValue]] | None = None
    model_contract: dict[str, JsonValue] = field(default_factory=dict)
    output_schema_state: OutputSchemaState = OutputSchemaState.UNKNOWN


@dataclass(frozen=True)
class TenantResources:
    models: list[ResourceRef]
    datasets: list[ResourceRef]
    tools: list[ResourceRef]
    agents: list[ResourceRef] = field(default_factory=list)
    agent_source_error: str | None = None
    model_source_error: str | None = None
    tool_source_error: str | None = None
    dataset_source_error: str | None = None


def _list_models(tenant_id: str) -> list[ProviderWithModelsResponse]:
    return ModelProviderService().get_models_by_model_type(tenant_id=tenant_id, model_type="llm")


def list_dataset_resources(
    tenant_id: str,
    account_id: str | None,
    *,
    query: str = "",
    ids: set[str] | None = None,
    include_details: bool = False,
) -> list[ResourceRef]:
    """Actor-scoped discovery metadata, never retrieval or node-binding authority.

    Read the native membership/access policies and precise RBAC permission keys.
    Do not use the tenant-wide inventory as a public catalogue or infer use from
    visibility. SQL closes before RBAC I/O; only authorized IDs reach document
    counts/tags, and neither document contents nor stored retrieval config load.
    """
    from enums.account import TenantAccountRole
    from services.enterprise.rbac_service import RBACService
    from services.knowledge.dataset_access import DatasetAccessRecord, DatasetAccessSnapshot, can_access_dataset

    if not account_id:
        return []
    with Session(db.engine) as session:
        role = session.scalar(
            select(TenantAccountJoin.role)
            .join(Account, Account.id == TenantAccountJoin.account_id)
            .where(
                TenantAccountJoin.tenant_id == tenant_id,
                TenantAccountJoin.account_id == account_id,
                Account.status == AccountStatus.ACTIVE,
            )
        )
        if role is None:
            return []
        statement = (
            select(
                Dataset.id,
                Dataset.name,
                Dataset.description,
                Dataset.permission,
                Dataset.maintainer,
                Dataset.provider,
                Dataset.indexing_technique,
            )
            .where(Dataset.tenant_id == tenant_id)
            .order_by(Dataset.id)
        )
        if query:
            statement = statement.where(Dataset.name.icontains(query, autoescape=True))
        if ids is not None:
            statement = statement.where(Dataset.id.in_(ids))
        rows = session.execute(statement).all()
        granted = (
            set(
                session.scalars(
                    select(DatasetPermission.dataset_id).where(
                        DatasetPermission.tenant_id == tenant_id,
                        DatasetPermission.account_id == account_id,
                        DatasetPermission.has_permission.is_(True),
                    )
                )
            )
            if not dify_config.RBAC_ENABLED
            else set()
        )
    permissions: dict[str, list[str]] = {}
    if dify_config.RBAC_ENABLED and rows:
        scope = RBACService.DatasetAccess.whitelist_resources(tenant_id, account_id)
        # Same whitelist/maintainer intersection as native DatasetService listing.
        rows = [
            row for row in rows if scope.unrestricted or row.id in scope.resource_ids or row.maintainer == account_id
        ]
        permissions = RBACService.DatasetPermissions.batch_get(tenant_id, account_id, [row.id for row in rows])
        rows = [
            row
            for row in rows
            # Native dataset listing and DatasetId RBAC checks preserve maintainer access.
            if row.maintainer == account_id
            or {"dataset.acl.preview", "dataset.preview", "dataset.full_access"}.intersection(
                permissions.get(row.id, [])
            )
        ]
    elif not dify_config.RBAC_ENABLED:
        rows = [
            row
            for row in rows
            if can_access_dataset(
                DatasetAccessSnapshot(
                    DatasetAccessRecord(row.id, tenant_id, row.maintainer, row.permission), row.id in granted
                ),
                actor_id=account_id,
                workspace_role=str(role),
            )
            and (role != TenantAccountRole.DATASET_OPERATOR or row.id in granted)
        ]
    if not rows:
        return []
    counts: dict[str, dict[str, int]] = {}
    tags: dict[str, list[str]] = {}
    if include_details:
        visible_ids = [row.id for row in rows]
        with Session(db.engine) as session:
            for dataset_id, status, count in session.execute(
                select(Document.dataset_id, Document.indexing_status, func.count())
                .where(
                    Document.tenant_id == tenant_id,
                    Document.dataset_id.in_(visible_ids),
                    Document.enabled.is_(True),
                    Document.archived.is_(False),
                )
                .group_by(Document.dataset_id, Document.indexing_status)
            ):
                counts.setdefault(dataset_id, {})[str(status)] = count
            for dataset_id, name in session.execute(
                select(TagBinding.target_id, Tag.name)
                .join(Tag, Tag.id == TagBinding.tag_id)
                .where(
                    TagBinding.tenant_id == tenant_id,
                    Tag.tenant_id == tenant_id,
                    Tag.type == "knowledge",
                    TagBinding.target_id.in_(visible_ids),
                )
                .order_by(TagBinding.target_id, Tag.name)
            ):
                tags.setdefault(dataset_id, []).append(name)
    result = []
    for row in rows:
        statuses = counts.get(row.id, {})
        total = sum(statuses.values())
        state = (
            "unknown"
            if row.provider == "external"
            else "empty"
            if not total
            else "indexed"
            if set(statuses) == {"completed"}
            else "indexing"
            if set(statuses).intersection({"waiting", "parsing", "cleaning", "splitting", "indexing", "paused"})
            else "unavailable"
        )
        can_use = (
            not dify_config.RBAC_ENABLED
            or row.maintainer == account_id
            or bool({"dataset.acl.use", "dataset.use", "dataset.full_access"}.intersection(permissions.get(row.id, [])))
        )
        configured = bool(row.indexing_technique or row.provider == "external")
        tag_text = ", ".join(tags.get(row.id, [])[:20])[:360]
        meta = (
            f"Available documents: {total}; status: {state}; use permission: {'allowed' if can_use else 'not allowed'}."
        )
        if tag_text:
            meta += f" Tags: {tag_text}."
        result.append(
            ResourceRef(
                id=str(row.id),
                label=str(row.name)[:255],
                description=str(row.description or "")[:1000],
                meta=meta,
                binding={"indexing_technique": row.indexing_technique},
                readiness="ready" if can_use and state == "indexed" else "waiting_setup",
                availability={
                    "catalogue": "visible",
                    "scope": "retrieval" if configured else "discovery_only",
                    "use": "allowed" if can_use else "not_allowed",
                    "documents": state,
                    "runtime": "unverified" if configured else "not_supported",
                },
            )
        )
    return result


def _list_datasets(tenant_id: str, account_id: str | None = None) -> list[ResourceRef]:
    return list_dataset_resources(tenant_id, account_id, include_details=True)


class _PartialToolInventoryError(Exception):
    def __init__(self, entries: list[ToolCatalogueEntry]) -> None:
        super().__init__("Workspace tool catalogue is incomplete")
        self.entries = entries


def _list_tools(tenant_id: str) -> list[ToolCatalogueEntry]:
    failures: list[str] = []
    entries = list(build_tool_catalogue(tenant_id, on_source_error=failures.append, complete_plugins=True))
    if failures:
        raise _PartialToolInventoryError(entries)
    return entries


def _authorized_providers(tenant_id: str, account_id: str | None) -> set[str]:
    """Tool provider ids with a credential row the acting member may use.

    A provider is usable when it needs no credentials, or when a
    ``tool_builtin_providers`` row in this tenant is visible to the member
    under the native per-credential policy
    (``CredentialQuery``). ``account_id=None`` (no acting
    member) sees team-shared rows only, never a teammate's private or
    partial-member credential. Only the ``provider`` column is selected.

    Each row contributes its raw id (hardcoded providers such as ``time``
    and full plugin ids) plus its native ``ToolProviderID`` canonical form,
    which maps legacy short ids (``google`` -> ``langgenius/google/google``).
    Matching stays on the full id, so another organization's plugin with
    the same short provider name never borrows the authorization.
    """
    raw_providers = application_services().credential_queries.list_visible_tool_provider_ids(
        workspace_id=tenant_id,
        actor_id=account_id,
    )
    authorized: set[str] = set()
    for raw in raw_providers:
        authorized.add(raw)
        try:
            authorized.add(str(ToolProviderID(raw)))
        except ValueError:
            continue
    return authorized


def _tool_readiness(entry: ToolCatalogueEntry, authorized: set[str] | None) -> tuple[str, str]:
    """``(readiness, note)``: "ready" unless the tool needs credentials the
    acting member cannot use.

    ``authorized is None`` means the authorization lookup itself failed
    (see the ``build_tools`` try/except below). An unverified authorization
    is never reported ready: the tool stays discoverable as missing_config
    with a note saying it could not be verified. Runtime authorization
    remains the final gate either way.
    """
    if entry.get("provider_type") == "mcp":
        # Native MCP configuration is workspace-scoped, not a builtin credential
        # row. Cached auth does not establish current remote authorization.
        return ("ready", "") if entry.get("mcp_cached_auth") else ("missing_config", SETUP_REQUIRED_NOTE)
    # API authorization belongs to its native owner, never builtin credential
    # rows. Public metadata cannot prove authorization even for an API tool
    # that uses no credentials; keep it bindable with an honest setup note.
    if entry.get("provider_type") == "api" or entry.get("authorization_metadata") == "unverified":
        return "missing_config", AUTHORIZATION_UNVERIFIED_NOTE
    if not entry.get("needs_credentials"):
        return "ready", ""
    if authorized is None:
        return "missing_config", AUTHORIZATION_UNVERIFIED_NOTE
    if entry["provider_name"] in authorized:
        return "ready", ""
    return "missing_config", SETUP_REQUIRED_NOTE


def _tool_ref(entry: ToolCatalogueEntry, authorized: set[str] | None) -> ResourceRef:
    readiness, note = _tool_readiness(entry, authorized)
    output_schema = entry.get("output_schema")
    description = str(entry.get("description") or "")
    # The readiness reason leads so a bounded rendering of a long description
    # (the discovery prompt line) never cuts it off.
    meta = f"{note} — {description}" if description and note else (note or description)
    return ResourceRef(
        id=tool_entry_identifier(entry),
        label=str(entry.get("tool_label") or entry["tool_name"]),
        meta=meta,
        readiness=readiness,
        output_schema_state=(
            OutputSchemaState.UNKNOWN
            if not isinstance(output_schema, dict)
            else OutputSchemaState.DECLARED
            if output_schema
            else OutputSchemaState.ABSENT
        ),
        description=description,
        capability=tool_capability_text(entry),
        needs_credentials=entry.get("needs_credentials", False),
        plugin_id=entry.get("plugin_id", ""),
        binding={
            "provider_id": entry["provider_name"],
            "provider_name": entry["provider_name"],
            "tool_name": entry["tool_name"],
            "tool_label": str(entry.get("tool_label") or entry["tool_name"]),
            "provider_type": entry.get("provider_type", "builtin"),
            "plugin_unique_identifier": entry.get("plugin_unique_identifier", ""),
        },
        parameter_contract=[
            {
                "name": str(p.get("name") or ""),
                "form": str(p.get("form") or "llm"),
                "type": str(p.get("type") or ""),
                "required": p.get("required") is True,
                "has_default": p.get("default") is not None,
            }
            for p in entry["parameters"]
            if isinstance(p, dict)
        ]
        if "parameters" in entry
        else None,
        declaration_digest=canonical_digest(
            {
                **({"input_schema": entry["input_schema"]} if "input_schema" in entry else {}),
                "parameters": entry.get("parameters", []),
                "output_schema": entry.get("output_schema", {}),
            }
        ),
        availability={
            "catalogue": "installed",
            "configuration": "configured" if readiness == "ready" else "needs_setup",
            "runtime": "unverified",
            "lifecycle": "not_reported",
        },
    )


def _safe(build, source: str, errors: dict[str, str]) -> list:
    try:
        return build()
    except Exception as exc:  # a missing/mis-configured source degrades to empty, never raises
        diagnostics.report("inventory_unavailable", error=exc)
        errors[source] = "inventory_unavailable"
        logger.warning(
            "Dify Builder: resource source %r failed for the current tenant; retaining source availability as unknown",
            source,
            exc_info=True,
        )
        return [_tool_ref(entry, None) for entry in exc.entries] if isinstance(exc, _PartialToolInventoryError) else []


def list_tenant_resources(
    tenant_id: str, *, account_id: str | None = None, selected_agent_ids: frozenset[str] = frozenset()
) -> TenantResources:
    """``account_id`` is the acting member whose credential visibility decides
    tool readiness; ``None`` (no acting member) counts team-shared
    credentials only. Knowledge metadata requires an active acting member and
    native access checks; models do not depend on it.

    With selected_agent_ids, resolve only those confirmed identities through the
    same current eligibility/access filters; discovery otherwise stays bounded.
    """

    def build_models():
        models: list[ResourceRef] = []
        for prov in _list_models(tenant_id):
            for m in prov.models:
                name = m.model
                if not name or m.deprecated:
                    continue
                raw_status = m.status
                status = str(raw_status.value if isinstance(raw_status, Enum) else raw_status)
                if status in {"disabled", "deprecated", "retired"}:
                    continue
                model_id = f"{prov.provider}/{name}"
                properties = m.model_properties or {}
                raw_mode = properties.get(ModelPropertyKey.MODE) if isinstance(properties, dict) else None
                mode = str(raw_mode.value if isinstance(raw_mode, Enum) else raw_mode) if raw_mode is not None else ""
                contract: dict[str, JsonValue] = {}
                if mode in {"chat", "completion"}:
                    contract["mode"] = mode
                raw_features = m.features
                if isinstance(raw_features, list):
                    contract["features"] = [
                        str(feature.value if isinstance(feature, Enum) else feature) for feature in raw_features
                    ]
                models.append(
                    ResourceRef(
                        id=model_id,
                        label=model_id,
                        readiness="ready" if status == "active" else "missing_config",
                        binding={"provider": str(prov.provider), "name": str(name)},
                        model_contract=contract,
                        availability={
                            "catalogue": "visible",
                            "configuration": "configured" if status == "active" else "unknown",
                            "runtime": "unverified",
                            "lifecycle": "not_reported",
                        },
                    )
                )
        return models

    def build_datasets():
        return [
            d if isinstance(d, ResourceRef) else ResourceRef(id=str(d.id), label=str(d.name))
            for d in _list_datasets(tenant_id, account_id)
        ]

    def build_tools():
        tools = _list_tools(tenant_id)
        # Only pay for the authorization query when some listed tool would
        # actually be gated on it -- a tenant with no credentialed tools
        # installed never needs to touch tool_builtin_providers.
        authorized: set[str] | None = None
        if any(
            t.get("needs_credentials")
            and t.get("provider_type") not in {"api", "mcp"}
            and t.get("authorization_metadata") != "unverified"
            for t in tools
        ):
            try:
                authorized = _authorized_providers(tenant_id, account_id)
            except Exception as exc:  # the lookup degrades to "unknown", not "none authorized"
                logger.warning(
                    "Dify Builder: resource source %r failed for the current tenant; treating as empty",
                    "tool authorization",
                    exc_info=True,
                )
                diagnostics.report("authorization_lookup_failed", error=exc)
                authorized = None
        return [_tool_ref(t, authorized) for t in tools]

    source_errors: dict[str, str] = {}
    models = _safe(build_models, "models", source_errors)
    datasets = _safe(build_datasets, "datasets", source_errors)
    tools = _safe(build_tools, "tools", source_errors)
    agents: list[ResourceRef] = []
    agent_source_error = None
    if account_id is not None:
        try:
            from services.dify_builder.agent_catalog import AgentCatalogService

            with Session(db.engine) as session:
                catalog = AgentCatalogService(session)
                if selected_agent_ids:
                    candidates = catalog.resolve_candidates(
                        tenant_id=tenant_id, actor_id=account_id, app_id=None, agent_ids=selected_agent_ids
                    )
                else:
                    candidates = catalog.list_candidates(
                        tenant_id=tenant_id, actor_id=account_id, app_id=None, query=None
                    )

            capability_sources = {
                "published_snapshot.summary": "published snapshot summary",
                "public_roster.description": "public roster description (no published summary)",
                "node_job_required": "no published capability summary",
            }
            agents = [
                ResourceRef(
                    id=item.resource_id,
                    label=item.name,
                    meta=(
                        (
                            f"Published version {item.display_version} (snapshot {item.snapshot_id}); "
                            if item.display_version is not None
                            else f"Snapshot revision {item.snapshot_version} (snapshot {item.snapshot_id}); "
                            "public version unavailable; "
                        )
                        + "Reference eligible for this member in this workspace "
                        "(actor-scoped published catalog); runtime authorization unverified. "
                        "Outputs must be declared by the node job. "
                        f"{SETUP_REQUIRED_NOTE if item.readiness == 'missing_config' else ''} "
                        f"{capability_sources[item.capability_source]}: "
                        f"{item.description}"
                    ),
                    readiness=item.readiness,
                    description=item.description,
                    capability=item.capability,
                    agent_contract={
                        "agent_id": item.agent_id,
                        "snapshot_id": item.snapshot_id,
                        "display_version": item.display_version,
                        "snapshot_version": item.snapshot_version,
                        "capability": item.capability[:4000],
                        "capability_source": item.capability_source,
                        "reference_permitted": item.reference_permitted,
                        "reference_permission_source": "actor_scoped_published_catalog",
                        "runtime_authorization": "unverified",
                        "input_schema": item.input_schema,
                        "input_contract_source": item.input_contract_source,
                        "dependencies": list(item.dependencies),
                        "output_schema": item.output_schema,
                        "output_contract_source": item.output_contract_source,
                    },
                )
                for item in candidates
            ]
        except Exception as exc:
            diagnostics.report("inventory_unavailable", error=exc)
            # Preserve source unavailability separately from a successful empty
            # query, without exposing internal failure/configuration details.
            agent_source_error = "Published Agent catalog unavailable"
            logger.warning("Dify Builder: published Agent catalog unavailable")
    return TenantResources(
        models=models,
        datasets=datasets,
        tools=tools,
        agents=agents,
        agent_source_error=agent_source_error,
        model_source_error=source_errors.get("models"),
        tool_source_error=source_errors.get("tools"),
        dataset_source_error=source_errors.get("datasets"),
    )


def tool_parameter_context(tenant_id: str, graph: dict[str, Any]) -> str:
    """Public installed action contracts for the graph's exact Tool identities.

    Repair/edit cognition needs parameter meanings as well as parameter names.
    Native node data stores bindings, not action descriptions. Reuse the public
    catalogue without credential lookup, decryption, authorization or invocation;
    this is declaration evidence only, never a readiness or execution claim.
    """
    targets = {
        (
            str(data.get("provider_id") or data.get("provider_name") or ""),
            str(data.get("tool_name") or ""),
            str(data.get("provider_type") or "builtin"),
        )
        for node in graph.get("nodes", [])
        if isinstance(data := node.get("data"), dict) and data.get("type") == "tool"
    }
    if not targets:
        return ""
    try:
        entries = _list_tools(tenant_id)
    except Exception as exc:
        diagnostics.report("inventory_unavailable", error=exc, fallback_used=True)
        return "Tool parameter declarations unavailable; do not invent action parameters or meanings."
    matched = [
        entry for entry in entries if (entry["provider_name"], entry["tool_name"], entry["provider_type"]) in targets
    ]
    sections = [format_tool_builder_context(entry) for entry in matched]
    selected = [
        (node["id"], entry)
        for node in graph.get("nodes", [])
        if isinstance(node.get("id"), str) and isinstance(data := node.get("data"), dict) and data.get("type") == "tool"
        for entry in matched
        if entry["provider_type"] != "api"
        and (entry["provider_name"], entry["tool_name"], entry["provider_type"])
        == (
            str(data.get("provider_id") or data.get("provider_name") or ""),
            str(data.get("tool_name") or ""),
            str(data.get("provider_type") or "builtin"),
        )
        and (
            not data.get("plugin_unique_identifier")
            or data["plugin_unique_identifier"] == entry.get("plugin_unique_identifier")
        )
    ]
    sections.append(format_selected_plugin_tool_output_context(selected))
    if len(matched) < len(targets):
        sections.append("Some Tool action declarations are unavailable; do not invent their parameters or meanings.")
    return "\n\n".join(sections)
