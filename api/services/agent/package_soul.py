"""Resolve portable Agent package references using facts from the target workspace."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass

from pydantic import BaseModel

from models.agent_config_entities import AgentSoulConfig
from services.agent.dsl_entities import AgentPackage, make_portable_agent_soul, portable_ref
from services.agent.editing_view import with_hidden_settings
from services.agent.package_store import PackageSoulFacts
from services.entities.dsl_entities import DslImportWarning


def keep_hidden_soul_values(saved: AgentSoulConfig, sent: AgentSoulConfig) -> AgentSoulConfig:
    """``sent`` with everything the app folder hides as ``saved`` has it, such as accounts, secrets and approvals."""
    saved_data, sent_data = (soul.model_dump(mode="json") for soul in (saved, sent))
    return AgentSoulConfig.model_validate(with_hidden_settings(saved_data, sent_data))


@dataclass(frozen=True)
class SavedAgent:
    """What a standalone Agent had saved when it was exported for editing. ``token`` names that state."""

    token: str
    soul: AgentSoulConfig

    def with_hidden(self, agent: AgentPackage) -> AgentPackage:
        """``agent`` with what its folder hides, such as the ids its prompt mentions contacts by."""
        return agent.model_copy(update={"soul": keep_hidden_soul_values(self.soul, agent.soul)})


def _needs_reconnecting(item: BaseModel, shown: BaseModel, *, in_place: bool) -> bool:
    """A new Agent's references always need reconnecting; an updated Agent's only where nothing private remains."""
    return not in_place or item == shown


def resolve_package_soul(
    *,
    package: AgentPackage,
    package_path: str,
    facts: PackageSoulFacts,
    previous: AgentSoulConfig | None,
    authorized_spaces: Collection[str] = (),
) -> tuple[AgentSoulConfig, list[DslImportWarning]]:
    """Return a localized Soul and ordered warnings without modifying the package.

    The caller supplies facts scoped to the target workspace and the given Soul,
    after materializing any archive assets. Unavailable references are marked
    missing. No persistence or storage is accessed by this policy.

    ``previous`` is the Agent's saved Soul when an import updates the Agent in place, and None for a new Agent.
    A new Agent's tools, secrets and contacts always need reconnecting, and its KnowledgeFS grants always need
    reselecting. An updated Agent keeps the grants it already had, and is warned only about references the
    package left without their private parts. It also keeps the id of an unavailable dataset, so saving the same
    package again changes nothing. ``authorized_spaces`` are the control spaces the caller was just allowed to use,
    which need no reselecting.
    """
    soul = package.soul.model_copy(deep=True)
    in_place = previous is not None
    previous_spaces = previous.knowledge.spaces if previous is not None else []
    shown = make_portable_agent_soul(soul)
    warnings = [
        DslImportWarning(
            code=f"agent_{asset.kind}_omitted",
            path=f"{package_path}.omitted_assets",
            message=f"Agent {asset.kind} {asset.name!r} was not included in the portable package.",
            details={"kind": asset.kind, "name": asset.name},
        )
        for asset in package.omitted_assets
    ]
    warnings.extend(_mark_missing_package_assets(soul=soul, facts=facts, package_path=package_path))
    for tool_index, (tool, shown_tool) in enumerate(zip(soul.tools.dify_tools, shown.tools.dify_tools, strict=True)):
        tool_label = tool.tool_name or tool.provider or tool.provider_id
        if _needs_reconnecting(tool, shown_tool, in_place=in_place):
            warnings.append(
                DslImportWarning(
                    code="agent_tool_authorization_required",
                    path=f"{package_path}.soul.tools.dify_tools.{tool_index}",
                    message=(
                        f"Agent tool {tool_label!r} has no account of its own. It uses the workspace's default "
                        "account, if there is one."
                    ),
                    details={
                        "provider": tool.provider or tool.provider_id,
                        "tool_name": tool.tool_name,
                    },
                )
            )
    secret_refs = list(zip(soul.env.secret_refs, shown.env.secret_refs, strict=True))
    for cli_tool, shown_cli_tool in zip(soul.tools.cli_tools, shown.tools.cli_tools, strict=True):
        secret_refs.extend(zip(cli_tool.env.secret_refs, shown_cli_tool.env.secret_refs, strict=True))
    for secret_ref, shown_secret_ref in secret_refs:
        secret_name = secret_ref.name or secret_ref.env_name or secret_ref.key
        if _needs_reconnecting(secret_ref, shown_secret_ref, in_place=in_place):
            warnings.append(
                DslImportWarning(
                    code="agent_secret_required",
                    path=f"{package_path}.soul.env.secret_refs",
                    message=f"Agent secret {secret_name!r} must be configured.",
                    details={"name": secret_name},
                )
            )
    contacts = zip(soul.human.contacts, shown.human.contacts, strict=True)
    for contact_index, (contact, shown_contact) in enumerate(contacts):
        if _needs_reconnecting(contact, shown_contact, in_place=in_place):
            warnings.append(
                DslImportWarning(
                    code="agent_human_contact_unresolved",
                    path=f"{package_path}.soul.human.contacts.{contact_index}",
                    message=f"Human contact {contact.name or contact.email or 'contact'!r} must be reselected.",
                    details={"name": contact.name, "email": contact.email},
                )
            )
    for set_index, knowledge_set in enumerate(soul.knowledge.sets):
        for dataset_index, dataset in enumerate(knowledge_set.datasets):
            if dataset.id not in facts.dataset_ids:
                dataset_name = dataset.name or "Knowledge"
                if not in_place:
                    dataset.id = portable_ref("missing-dataset", f"{dataset.id}:{dataset_name}")
                warnings.append(
                    DslImportWarning(
                        code="agent_knowledge_unresolved",
                        path=f"{package_path}.soul.knowledge.sets.{set_index}.datasets.{dataset_index}",
                        message=f"Knowledge Base {dataset_name!r} is unavailable in the target workspace.",
                        details={"name": dataset_name},
                    )
                )
    # A portable configuration carries references, not the source app's access grants. Require explicit
    # reselection even for a same-tenant import so import cannot silently publish new knowledge access; a grant an
    # updated Agent already had is not new access, so it keeps its state.
    granted = {(space.id, space.control_space_id): space.is_missing for space in previous_spaces}
    for index, space in enumerate(soul.knowledge.spaces):
        if space.control_space_id not in authorized_spaces:
            space.is_missing = space.is_missing or granted.get((space.id, space.control_space_id), True)
        if space.is_missing:
            warnings.append(
                DslImportWarning(
                    code="agent_knowledge_fs_rebind_required",
                    path=f"{package_path}.soul.knowledge.spaces.{index}",
                    message=f"Agent Knowledge Base {space.name!r} must be reselected in the target workspace.",
                    details={"name": space.name},
                )
            )
    return AgentSoulConfig.model_validate(soul.model_dump(mode="json")), warnings


def _mark_missing_package_assets(
    *,
    soul: AgentSoulConfig,
    facts: PackageSoulFacts,
    package_path: str,
) -> list[DslImportWarning]:
    """Mark unavailable assets on a private Soul copy and return warnings in legacy order.

    The caller must supply tenant-scoped facts. Already missing assets are left
    untouched and available assets retain their original identifiers.
    """
    warnings: list[DslImportWarning] = []
    # Legacy DSLs can retain source-workspace ids without an is_missing flag.
    # Local records establish availability for materialized archive resources.
    for file_kind, valid_ids in (("tool_file", facts.tool_file_ids), ("upload_file", facts.upload_file_ids)):
        for kind, field, items in (
            ("skill", "config_skills", soul.config_skills),
            ("file", "config_files", soul.config_files),
        ):
            for index, item in enumerate(items):
                if not item.is_missing and item.file_kind == file_kind and item.file_id not in valid_ids:
                    item.file_id = ""
                    item.is_missing = True
                    warnings.append(
                        DslImportWarning(
                            code=f"agent_{kind}_missing",
                            path=f"{package_path}.soul.{field}.{index}",
                            message=f"Agent {kind} {item.name!r} is unavailable in the target workspace.",
                            details={"kind": kind, "name": item.name},
                        )
                    )
    return warnings


def workspace_skill_import_warnings(missing_names: Sequence[str]) -> list[DslImportWarning]:
    """Build unresolved workspace Skill warnings in the exact import order.

    Preconditions: ``missing_names`` lists Skill names absent from the target tenant.
    Postconditions: returns detached ``DslImportWarning`` items without performing I/O.
    """
    return [
        DslImportWarning(
            code="agent_workspace_skill_unresolved",
            path="agent.workspace_skills",
            message=f"Workspace Skill {name!r} is unavailable in the target workspace.",
            details={"name": name},
        )
        for name in missing_names
    ]
