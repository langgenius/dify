"""Portable Agent package serialization and materialization.

Agent runtime configuration is split across immutable Soul snapshots and
workflow-node bindings, while App and Snippet DSLs must be independent of the
source workspace's database identifiers. This module owns that translation.
It deliberately excludes stored credentials from portable packages.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping
from typing import Any, cast
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from core.workflow.nodes.agent_v2.validators import WorkflowAgentNodeValidator
from domain.workflow.agent_node import is_dify_agent_node_data
from libs.datetime_utils import naive_utc_now
from models import Account
from models.agent import (
    APP_BACKED_AGENT_SOURCES,
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigRevision,
    AgentConfigRevisionOperation,
    AgentConfigSnapshot,
    AgentIconType,
    AgentKind,
    AgentScope,
    AgentSource,
    AgentStatus,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import AgentSoulConfig, WorkflowNodeJobConfig
from models.agent_soul_state import agent_soul_has_model
from models.model import App, AppModelConfig, UploadFile
from models.skill import AgentSkillBinding, AgentSkillBindingSnapshot, Skill
from models.tools import ToolFile
from models.workflow import Workflow
from repositories.external_agents.workflow_bindings import project_external_bindings
from repositories.file.upload_file_repository import lock_and_validate_owned_upload_files_in_session
from services.agent.dependency_service import extract_agent_soul_dependencies
from services.agent.dsl_entities import (
    AGENT_NODE_JOB_DSL_KEY,
    AGENT_PACKAGE_REF_KEY,
    AgentNodeBindingDict,
    AgentNodeGraphDict,
    AgentPackage,
    AgentPackageMetadata,
    AgentPackageWorkspaceSkill,
    make_portable_agent_package,
    portable_ref,
)
from services.agent.knowledge_datasets import get_tenant_knowledge_dataset_rows
from services.agent.package_resource_exporter import AgentPackageResourceExporter
from services.agent.roster_service import AgentRosterService
from services.agent.session_policy import (
    apply_workflow_agent_session_policy_to_node_data,
    merge_workflow_agent_session_policy,
)
from services.entities.dsl_entities import DslImportWarning
from services.file_reference_parser import trusted_upload_file_ids


class AgentPackageImportResult(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    agent: Agent
    snapshot: AgentConfigSnapshot
    warnings: list[DslImportWarning] = Field(default_factory=list)


class AgentDslService:
    """Coordinates portable Agent packages with persisted Agent resources."""

    session: Session

    def __init__(self, session: Session) -> None:
        self.session = session

    def export_agent_app(self, *, app: App, version_id: UUID | None) -> tuple[str, dict[str, AgentPackage]]:
        """Export a visible version, or the shared draft with an active snapshot fallback."""

        agent = self.session.scalar(
            select(Agent)
            .where(
                Agent.tenant_id == app.tenant_id,
                Agent.app_id == app.id,
                Agent.scope == AgentScope.ROSTER,
                Agent.source.in_(APP_BACKED_AGENT_SOURCES),
                Agent.status == AgentStatus.ACTIVE,
            )
            .limit(1)
        )
        if agent is None:
            raise ValueError("Agent App has no active backing Agent.")

        draft = None
        snapshot_id = agent.active_config_snapshot_id
        if version_id is not None:
            snapshot = AgentRosterService(self.session).get_visible_agent_version_snapshot(
                tenant_id=app.tenant_id, agent_id=agent.id, version_id=version_id
            )
            snapshot_id = snapshot.id
            soul = AgentSoulConfig.model_validate(snapshot.config_snapshot_dict)
        else:
            draft = self.session.scalar(
                select(AgentConfigDraft)
                .where(
                    AgentConfigDraft.tenant_id == app.tenant_id,
                    AgentConfigDraft.agent_id == agent.id,
                    AgentConfigDraft.draft_type == AgentConfigDraftType.DRAFT,
                    AgentConfigDraft.draft_owner_key == "",
                )
                .limit(1)
            )
            if draft is not None:
                soul = AgentSoulConfig.model_validate(draft.config_snapshot_dict)
            else:
                snapshot = self._require_snapshot(
                    tenant_id=app.tenant_id,
                    agent_id=agent.id,
                    snapshot_id=snapshot_id,
                )
                soul = AgentSoulConfig.model_validate(snapshot.config_snapshot_dict)

        package_ref = "agent_1"
        workspace_skills = self._workspace_skills_for_export(
            tenant_id=app.tenant_id,
            agent_id=agent.id,
            snapshot_id=snapshot_id,
            include_draft=draft is not None,
        )
        return package_ref, {package_ref: make_portable_agent_package(agent, soul, workspace_skills=workspace_skills)}

    def export_workflow_packages(
        self,
        *,
        workflow: Workflow,
        graph: AgentNodeGraphDict,
        resource_exporter: AgentPackageResourceExporter | None = None,
    ) -> tuple[dict[str, Any], dict[str, AgentPackage]]:
        """Replace owned bindings with portable packages and their saved node policies.

        Preconditions: workflow and graph belong to the admitted export owner.
        Postconditions: exported modes match persisted jobs; the source graph and
        its live session resources remain unchanged. Missing bindings fail before
        a portable package can be returned.
        """

        portable_graph = project_external_bindings(
            session=self.session, workflow=workflow, graph=copy.deepcopy(dict(graph)), portable=True
        )
        agent_nodes = dict(WorkflowAgentNodeValidator.iter_agent_v2_nodes(portable_graph))
        if not agent_nodes:
            return portable_graph, {}

        bindings = self.session.scalars(
            select(WorkflowAgentNodeBinding).where(
                WorkflowAgentNodeBinding.tenant_id == workflow.tenant_id,
                WorkflowAgentNodeBinding.app_id == workflow.app_id,
                WorkflowAgentNodeBinding.workflow_id == workflow.id,
                WorkflowAgentNodeBinding.workflow_version == workflow.version,
                WorkflowAgentNodeBinding.node_id.in_(list(agent_nodes)),
            )
        ).all()
        bindings_by_node = {binding.node_id: binding for binding in bindings}
        packages: dict[str, AgentPackage] = {}
        package_refs_by_source: dict[tuple[str, str], str] = {}

        for node_id, raw_node_data in agent_nodes.items():
            node_data = cast(dict[str, Any], raw_node_data)
            binding = bindings_by_node.get(node_id)
            if binding is None or not binding.agent_id or not binding.current_snapshot_id:
                raise ValueError(f"Workflow Agent node {node_id} has no complete persisted binding.")
            agent = self._require_agent(tenant_id=workflow.tenant_id, agent_id=binding.agent_id)
            snapshot = self._require_snapshot(
                tenant_id=workflow.tenant_id,
                agent_id=agent.id,
                snapshot_id=binding.current_snapshot_id,
            )
            source_key = (agent.id, snapshot.id)
            package_ref = package_refs_by_source.get(source_key)
            if package_ref is None:
                package_ref = f"agent_{len(packages) + 1}"
                package_refs_by_source[source_key] = package_ref
                if resource_exporter is not None:
                    packages[package_ref] = resource_exporter.collect_package(
                        session=self.session,
                        agent=agent,
                        soul=AgentSoulConfig.model_validate(snapshot.config_snapshot_dict),
                        snapshot_id=snapshot.id,
                        package_ref=package_ref,
                    )
                else:
                    packages[package_ref] = make_portable_agent_package(
                        agent,
                        AgentSoulConfig.model_validate(snapshot.config_snapshot_dict),
                        workspace_skills=self._workspace_skills_for_export(
                            tenant_id=workflow.tenant_id,
                            agent_id=agent.id,
                            snapshot_id=snapshot.id,
                            include_draft=False,
                        ),
                    )
            portable_binding: AgentNodeBindingDict = {
                "binding_type": binding.binding_type.value,
                AGENT_PACKAGE_REF_KEY: package_ref,
            }
            node_data["agent_binding"] = portable_binding
            node_job = WorkflowNodeJobConfig.model_validate(binding.node_job_config_dict)
            node_data[AGENT_NODE_JOB_DSL_KEY] = node_job.model_dump(mode="json")
            apply_workflow_agent_session_policy_to_node_data(node_data=node_data, node_job=node_job)

        return portable_graph, packages

    @staticmethod
    def graph_without_package_bindings(graph: Mapping[str, Any]) -> dict[str, Any]:
        """Return a graph that can be created before package ids are materialized."""

        result = copy.deepcopy(dict(graph))
        for _node_id, raw_node_data in WorkflowAgentNodeValidator.iter_agent_v2_nodes(result):
            node_data = cast(dict[str, Any], raw_node_data)
            binding = node_data.get("agent_binding")
            if isinstance(binding, Mapping) and binding.get(AGENT_PACKAGE_REF_KEY):
                node_data.pop("agent_binding", None)
            node_data.pop(AGENT_NODE_JOB_DSL_KEY, None)
        return result

    def import_agent_app_package(
        self,
        *,
        app: App,
        account: Account,
        package: AgentPackage,
    ) -> AgentPackageImportResult:
        """Create the imported backing Agent and its editable unpublished draft."""

        soul, warnings = self.resolve_package_soul(
            tenant_id=app.tenant_id,
            package=package,
            package_path="agent",
        )
        if app.app_model_config_with_session(session=self.session) is None:
            model_config = AppModelConfig(app_id=app.id, created_by=account.id, updated_by=account.id)
            self.session.add(model_config)
            self.session.flush()
            app.app_model_config_id = model_config.id

        metadata = package.metadata
        agent = AgentRosterService(self.session).create_backing_agent_for_app(
            tenant_id=app.tenant_id,
            account_id=account.id,
            app_id=app.id,
            name=self.unique_roster_name(tenant_id=app.tenant_id, requested=app.name or metadata.name),
            description=app.description or metadata.description,
            role=metadata.role,
            icon_type=self._agent_icon_type(app.icon_type),
            icon=app.icon,
            icon_background=app.icon_background,
            source=AgentSource.IMPORTED,
            initial_soul=soul,
            revision_operation=AgentConfigRevisionOperation.IMPORT_PACKAGE,
        )
        snapshot = self._require_snapshot(
            tenant_id=app.tenant_id,
            agent_id=agent.id,
            snapshot_id=agent.active_config_snapshot_id,
        )
        self._restore_workspace_skill_bindings(
            tenant_id=app.tenant_id,
            agent=agent,
            snapshot=snapshot,
            package=package,
            warnings=warnings,
            account_id=account.id,
        )
        self.session.add(
            AgentConfigDraft(
                tenant_id=app.tenant_id,
                agent_id=agent.id,
                draft_type=AgentConfigDraftType.DRAFT,
                account_id=None,
                draft_owner_key="",
                base_snapshot_id=snapshot.id,
                home_snapshot_id=snapshot.home_snapshot_id,
                config_snapshot=soul,
                created_by=account.id,
                updated_by=account.id,
            )
        )
        agent.active_config_is_published = False
        app.name = app.name or metadata.name
        if not app.description:
            app.description = metadata.description
        self.session.flush()
        return AgentPackageImportResult(agent=agent, snapshot=snapshot, warnings=warnings)

    def import_workflow_packages(
        self,
        *,
        workflow: Workflow,
        portable_graph: Mapping[str, Any],
        raw_packages: Mapping[str, Any],
        account: Account,
    ) -> tuple[dict[str, Any], list[DslImportWarning], set[str]]:
        """Materialize packaged Agents and destination-owned session policies.

        Preconditions: workflow is the admitted destination draft in the caller's
        transaction; portable packages pass their schema validation. Postconditions:
        every imported node keeps its saved mode with a new server generation,
        graph and binding agree, and source live session resources are untouched.
        Invalid package references raise ValueError before the caller commits.
        """

        graph = copy.deepcopy(dict(portable_graph))
        packages = {key: AgentPackage.model_validate(value) for key, value in raw_packages.items()}
        previous_bindings = self.session.scalars(
            select(WorkflowAgentNodeBinding).where(
                WorkflowAgentNodeBinding.tenant_id == workflow.tenant_id,
                WorkflowAgentNodeBinding.app_id == workflow.app_id,
                WorkflowAgentNodeBinding.workflow_id == workflow.id,
                WorkflowAgentNodeBinding.workflow_version == Workflow.VERSION_DRAFT,
            )
        ).all()
        retirement_candidates = {
            binding.agent_id
            for binding in previous_bindings
            if binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT and binding.agent_id
        }
        for binding in previous_bindings:
            self.session.delete(binding)
        self.session.flush()
        warnings: list[DslImportWarning] = []

        for node_id, raw_node_data in WorkflowAgentNodeValidator.iter_agent_v2_nodes(graph):
            node_data = cast(dict[str, Any], raw_node_data)
            raw_binding = node_data.get("agent_binding")
            if not isinstance(raw_binding, Mapping):
                continue
            package_ref = raw_binding.get(AGENT_PACKAGE_REF_KEY)
            if not isinstance(package_ref, str):
                continue
            package = packages.get(package_ref)
            if package is None:
                raise ValueError(f"Workflow Agent node {node_id} references unknown package {package_ref!r}.")

            try:
                WorkflowAgentBindingType(str(raw_binding.get("binding_type")))
            except ValueError as exc:
                raise ValueError(f"Workflow Agent node {node_id} has an invalid binding type.") from exc

            imported = self._create_imported_inline_agent(
                workflow=workflow,
                node_id=node_id,
                account=account,
                package=package,
                package_path=f"agent_packages.{package_ref}",
            )

            node_job = WorkflowNodeJobConfig.model_validate(node_data.get(AGENT_NODE_JOB_DSL_KEY) or {})
            node_job = merge_workflow_agent_session_policy(
                previous=None,
                node_job=node_job,
                requested_enabled=node_job.continue_agent_session,
            )
            apply_workflow_agent_session_policy_to_node_data(node_data=node_data, node_job=node_job)
            binding = WorkflowAgentNodeBinding(
                tenant_id=workflow.tenant_id,
                app_id=workflow.app_id,
                workflow_id=workflow.id,
                workflow_version=workflow.version,
                node_id=node_id,
                binding_type=WorkflowAgentBindingType.INLINE_AGENT,
                agent_id=imported.agent.id,
                current_snapshot_id=imported.snapshot.id,
                node_job_config=node_job,
                created_by=account.id,
                updated_by=account.id,
            )
            self.session.add(binding)
            self.session.flush()
            node_job_file_ids = trusted_upload_file_ids(node_job.model_dump(mode="json"))
            if node_job_file_ids:
                lock_and_validate_owned_upload_files_in_session(
                    self.session,
                    tenant_id=workflow.tenant_id,
                    upload_file_ids=tuple(node_job_file_ids),
                )
            inline_binding: AgentNodeBindingDict = {
                "binding_type": WorkflowAgentBindingType.INLINE_AGENT.value,
                "agent_id": imported.agent.id,
                "current_snapshot_id": imported.snapshot.id,
            }
            node_data["agent_binding"] = inline_binding
            node_data.pop(AGENT_NODE_JOB_DSL_KEY, None)
            warnings.extend(imported.warnings)

        workflow.graph = json.dumps(graph)
        self.session.flush()
        return graph, warnings, retirement_candidates

    def clone_inline_binding_for_node(
        self,
        *,
        workflow: Workflow,
        node_id: str,
        source_agent: Agent,
        source_snapshot: AgentConfigSnapshot,
        account_id: str,
    ) -> tuple[Agent, AgentConfigSnapshot]:
        """Clone a same-workspace Inline Agent for a pasted target node."""

        soul = AgentSoulConfig.model_validate(source_snapshot.config_snapshot_dict)
        metadata = AgentPackageMetadata(
            name=source_agent.name,
            description=source_agent.description,
            role=source_agent.role,
            icon_type=source_agent.icon_type.value if source_agent.icon_type else None,
            icon=source_agent.icon,
            icon_background=source_agent.icon_background,
        )
        agent, snapshot = self._create_workflow_only_agent(
            workflow=workflow,
            node_id=node_id,
            account_id=account_id,
            metadata=metadata,
            soul=soul,
            source=AgentSource.WORKFLOW,
            operation=AgentConfigRevisionOperation.CREATE_VERSION,
        )
        return agent, snapshot

    def extract_package_dependencies(self, packages: Mapping[str, AgentPackage]) -> list[str]:
        dependencies: list[str] = []
        for package in packages.values():
            dependencies.extend(extract_agent_soul_dependencies(package.soul))
        return dependencies

    def _workspace_skills_for_export(
        self,
        *,
        tenant_id: str,
        agent_id: str,
        snapshot_id: str | None,
        include_draft: bool,
    ) -> list[AgentPackageWorkspaceSkill]:
        if include_draft:
            rows = list(
                self.session.execute(
                    select(AgentSkillBinding, Skill)
                    .join(Skill, Skill.id == AgentSkillBinding.skill_id)
                    .where(AgentSkillBinding.tenant_id == tenant_id, AgentSkillBinding.agent_id == agent_id)
                    .order_by(AgentSkillBinding.priority)
                )
            )
            if rows or not snapshot_id:
                return [
                    AgentPackageWorkspaceSkill(
                        name=skill.name,
                        display_name=skill.display_name,
                        description=skill.description,
                        priority=binding.priority,
                    )
                    for binding, skill in rows
                ]
        if snapshot_id:
            rows = list(
                self.session.execute(
                    select(AgentSkillBindingSnapshot, Skill)
                    .join(Skill, Skill.id == AgentSkillBindingSnapshot.skill_id)
                    .where(
                        AgentSkillBindingSnapshot.tenant_id == tenant_id,
                        AgentSkillBindingSnapshot.agent_id == agent_id,
                        AgentSkillBindingSnapshot.config_snapshot_id == snapshot_id,
                    )
                    .order_by(AgentSkillBindingSnapshot.priority)
                )
            )
        else:
            return []
        return [
            AgentPackageWorkspaceSkill(
                name=skill.name,
                display_name=skill.display_name,
                description=skill.description,
                priority=binding.priority,
            )
            for binding, skill in rows
        ]

    def _restore_workspace_skill_bindings(
        self,
        *,
        tenant_id: str,
        agent: Agent,
        snapshot: AgentConfigSnapshot,
        package: AgentPackage,
        warnings: list[DslImportWarning],
        account_id: str,
    ) -> None:
        for workspace_skill in sorted(package.workspace_skills, key=lambda item: item.priority):
            skill = self.session.scalar(
                select(Skill).where(Skill.tenant_id == tenant_id, Skill.name == workspace_skill.name).limit(1)
            )
            if skill is None:
                warnings.append(
                    DslImportWarning(
                        code="agent_workspace_skill_unresolved",
                        path="agent.workspace_skills",
                        message=f"Workspace Skill {workspace_skill.name!r} is unavailable in the target workspace.",
                        details={"name": workspace_skill.name},
                    )
                )
                continue
            self.session.add(
                AgentSkillBinding(
                    tenant_id=tenant_id,
                    agent_id=agent.id,
                    skill_id=skill.id,
                    priority=workspace_skill.priority,
                    created_by=account_id,
                )
            )
            self.session.add(
                AgentSkillBindingSnapshot(
                    tenant_id=tenant_id,
                    agent_id=agent.id,
                    config_snapshot_id=snapshot.id,
                    skill_id=skill.id,
                    priority=workspace_skill.priority,
                    created_by=account_id,
                )
            )

    def _create_imported_inline_agent(
        self,
        *,
        workflow: Workflow,
        node_id: str,
        account: Account,
        package: AgentPackage,
        package_path: str,
    ) -> AgentPackageImportResult:
        soul, warnings = self.resolve_package_soul(
            tenant_id=workflow.tenant_id,
            package=package,
            package_path=package_path,
        )
        agent, snapshot = self._create_workflow_only_agent(
            workflow=workflow,
            node_id=node_id,
            account_id=account.id,
            metadata=package.metadata,
            soul=soul,
            source=AgentSource.IMPORTED,
            operation=AgentConfigRevisionOperation.IMPORT_PACKAGE,
        )
        self._restore_workspace_skill_bindings(
            tenant_id=workflow.tenant_id,
            agent=agent,
            snapshot=snapshot,
            package=package,
            warnings=warnings,
            account_id=account.id,
        )
        upload_file_ids = [
            item.file_id for item in soul.config_files if item.file_kind == "upload_file" and not item.is_missing
        ]
        if upload_file_ids:
            self.session.execute(
                update(UploadFile)
                .where(UploadFile.tenant_id == workflow.tenant_id, UploadFile.id.in_(upload_file_ids))
                .values(used=True, used_by=account.id, used_at=naive_utc_now())
            )
        return AgentPackageImportResult(agent=agent, snapshot=snapshot, warnings=warnings)

    def _create_workflow_only_agent(
        self,
        *,
        workflow: Workflow,
        node_id: str,
        account_id: str,
        metadata: AgentPackageMetadata,
        soul: AgentSoulConfig,
        source: AgentSource,
        operation: AgentConfigRevisionOperation,
    ) -> tuple[Agent, AgentConfigSnapshot]:
        backing_app = AgentRosterService(self.session).create_hidden_backing_app_for_workflow_agent(
            tenant_id=workflow.tenant_id,
            account_id=account_id,
            name=metadata.name,
            description=metadata.description,
            icon_type=metadata.icon_type,
            icon=metadata.icon,
            icon_background=metadata.icon_background,
        )
        agent = Agent(
            tenant_id=workflow.tenant_id,
            name=metadata.name,
            description=metadata.description,
            role=metadata.role,
            icon_type=self._agent_icon_type(metadata.icon_type),
            icon=metadata.icon,
            icon_background=metadata.icon_background,
            agent_kind=AgentKind.DIFY_AGENT,
            scope=AgentScope.WORKFLOW_ONLY,
            source=source,
            app_id=workflow.app_id,
            backing_app_id=backing_app.id,
            workflow_id=workflow.id,
            workflow_node_id=node_id,
            status=AgentStatus.ACTIVE,
            created_by=account_id,
            updated_by=account_id,
        )
        self.session.add(agent)
        self.session.flush()
        snapshot = self._create_snapshot(
            tenant_id=workflow.tenant_id,
            agent=agent,
            account_id=account_id,
            soul=soul,
            operation=operation,
        )
        agent.active_config_snapshot_id = snapshot.id
        agent.active_config_has_model = agent_soul_has_model(soul)
        agent.active_config_is_published = True
        self.session.flush()
        return agent, snapshot

    def resolve_package_soul(
        self,
        *,
        tenant_id: str,
        package: AgentPackage,
        package_path: str,
    ) -> tuple[AgentSoulConfig, list[DslImportWarning]]:
        soul_data = package.soul.model_dump(mode="json")
        dataset_ids = [
            dataset["id"]
            for knowledge_set in soul_data.get("knowledge", {}).get("sets", [])
            for dataset in knowledge_set.get("datasets", [])
            if dataset.get("id")
        ]
        existing = get_tenant_knowledge_dataset_rows(
            session=self.session,
            tenant_id=tenant_id,
            dataset_ids=dataset_ids,
        )
        warnings = [
            DslImportWarning(
                code=f"agent_{asset.kind}_omitted",
                path=f"{package_path}.omitted_assets",
                message=f"Agent {asset.kind} {asset.name!r} was not included in the portable package.",
                details={"kind": asset.kind, "name": asset.name},
            )
            for asset in package.omitted_assets
        ]
        warnings.extend(
            self._mark_missing_package_assets(tenant_id=tenant_id, soul_data=soul_data, package_path=package_path)
        )
        for tool_index, tool in enumerate(package.soul.tools.dify_tools):
            tool_label = tool.tool_name or tool.provider or tool.provider_id
            warnings.append(
                DslImportWarning(
                    code="agent_tool_authorization_required",
                    path=f"{package_path}.soul.tools.dify_tools.{tool_index}",
                    message=f"Agent tool {tool_label!r} requires authorization.",
                    details={
                        "provider": tool.provider or tool.provider_id,
                        "tool_name": tool.tool_name,
                    },
                )
            )
        secret_refs = list(package.soul.env.secret_refs)
        for cli_tool in package.soul.tools.cli_tools:
            secret_refs.extend(cli_tool.env.secret_refs)
        for secret_ref in secret_refs:
            secret_name = secret_ref.name or secret_ref.env_name or secret_ref.key
            warnings.append(
                DslImportWarning(
                    code="agent_secret_required",
                    path=f"{package_path}.soul.env.secret_refs",
                    message=f"Agent secret {secret_name!r} must be configured.",
                    details={"name": secret_name},
                )
            )
        for contact_index, contact in enumerate(package.soul.human.contacts):
            warnings.append(
                DslImportWarning(
                    code="agent_human_contact_unresolved",
                    path=f"{package_path}.soul.human.contacts.{contact_index}",
                    message=f"Human contact {contact.name or contact.email or 'contact'!r} must be reselected.",
                    details={"name": contact.name, "email": contact.email},
                )
            )
        for set_index, knowledge_set in enumerate(soul_data.get("knowledge", {}).get("sets", [])):
            for dataset_index, dataset in enumerate(knowledge_set.get("datasets", [])):
                dataset_id = dataset.get("id")
                if dataset_id in existing:
                    continue
                dataset_name = dataset.get("name") or "Knowledge"
                dataset["id"] = portable_ref("missing-dataset", f"{dataset_id}:{dataset_name}")
                warnings.append(
                    DslImportWarning(
                        code="agent_knowledge_unresolved",
                        path=(f"{package_path}.soul.knowledge.sets.{set_index}.datasets.{dataset_index}"),
                        message=f"Knowledge Base {dataset_name!r} is unavailable in the target workspace.",
                        details={"name": dataset_name},
                    )
                )
        # A portable configuration carries references, not the source app's
        # access grants. Require explicit reselection even for a same-tenant
        # import so import cannot silently publish new knowledge access.
        for index, space in enumerate(soul_data.get("knowledge", {}).get("spaces", [])):
            space["is_missing"] = True
            warnings.append(
                DslImportWarning(
                    code="agent_knowledge_fs_rebind_required",
                    path=f"{package_path}.soul.knowledge.spaces.{index}",
                    message=f"Agent Knowledge Base {space['name']!r} must be reselected in the target workspace.",
                    details={"name": space["name"]},
                )
            )
        return AgentSoulConfig.model_validate(soul_data), warnings

    def _mark_missing_package_assets(
        self,
        *,
        tenant_id: str,
        soul_data: dict[str, Any],
        package_path: str,
    ) -> list[DslImportWarning]:
        """Mark unavailable asset references in place and return import warnings."""
        warnings: list[DslImportWarning] = []
        # Legacy DSLs can retain source-workspace ids without an is_missing flag.
        # Check local records so resources materialized from archives remain usable.
        asset_refs = [
            (kind, index, item)
            for kind, field in (("skill", "config_skills"), ("file", "config_files"))
            for index, item in enumerate(soul_data[field])
            if not item["is_missing"]
        ]
        for file_kind, model in (("tool_file", ToolFile), ("upload_file", UploadFile)):
            refs = [(kind, index, item) for kind, index, item in asset_refs if item["file_kind"] == file_kind]
            valid_ids: set[str] = set()
            for _, _, item in refs:
                try:
                    valid_ids.add(str(UUID(item["file_id"])))
                except ValueError:
                    continue
            existing_ids = (
                set(self.session.scalars(select(model.id).where(model.tenant_id == tenant_id, model.id.in_(valid_ids))))
                if valid_ids
                else set()
            )
            for kind, index, item in refs:
                if item["file_id"] in existing_ids:
                    continue
                item["file_id"] = ""
                item["is_missing"] = True
                warnings.append(
                    DslImportWarning(
                        code=f"agent_{kind}_missing",
                        path=f"{package_path}.soul.config_{'skills' if kind == 'skill' else 'files'}.{index}",
                        message=f"Agent {kind} {item['name']!r} is unavailable in the target workspace.",
                        details={"kind": kind, "name": item["name"]},
                    )
                )
        return warnings

    def _create_snapshot(
        self,
        *,
        tenant_id: str,
        agent: Agent,
        account_id: str,
        soul: AgentSoulConfig,
        operation: AgentConfigRevisionOperation,
    ) -> AgentConfigSnapshot:
        next_version = (
            self.session.scalar(
                select(func.max(AgentConfigSnapshot.version)).where(
                    AgentConfigSnapshot.tenant_id == tenant_id,
                    AgentConfigSnapshot.agent_id == agent.id,
                )
            )
            or 0
        ) + 1
        snapshot = AgentConfigSnapshot(
            tenant_id=tenant_id,
            agent_id=agent.id,
            version=next_version,
            config_snapshot=soul,
            home_snapshot_id=None,
            created_by=account_id,
        )
        self.session.add(snapshot)
        self.session.flush()
        upload_file_ids = trusted_upload_file_ids(soul.model_dump(mode="json"))
        if upload_file_ids:
            lock_and_validate_owned_upload_files_in_session(
                self.session,
                tenant_id=tenant_id,
                upload_file_ids=tuple(upload_file_ids),
            )
        revision = AgentConfigRevision(
            tenant_id=tenant_id,
            agent_id=agent.id,
            current_snapshot_id=snapshot.id,
            revision=1,
            operation=operation,
            created_by=account_id,
        )
        self.session.add(revision)
        self.session.flush()
        return snapshot

    def unique_roster_name(self, *, tenant_id: str, requested: str) -> str:
        candidates = [requested]
        for index in range(1, 100):
            suffix = " import" if index == 1 else f" import {index}"
            candidates.append(f"{requested[: 255 - len(suffix)]}{suffix}")
        existing = set(
            self.session.scalars(
                select(Agent.name).where(
                    Agent.tenant_id == tenant_id,
                    Agent.scope == AgentScope.ROSTER,
                    Agent.status == AgentStatus.ACTIVE,
                    Agent.name.in_(candidates),
                )
            ).all()
        )
        return next(candidate for candidate in candidates if candidate not in existing)

    def _require_agent(self, *, tenant_id: str, agent_id: str) -> Agent:
        agent = self.session.scalar(select(Agent).where(Agent.tenant_id == tenant_id, Agent.id == agent_id).limit(1))
        if agent is None:
            raise ValueError("Agent package source Agent is unavailable.")
        return agent

    def _require_snapshot(self, *, tenant_id: str, agent_id: str, snapshot_id: str | None) -> AgentConfigSnapshot:
        if not snapshot_id:
            raise ValueError("Agent package source snapshot is unavailable.")
        snapshot = self.session.scalar(
            select(AgentConfigSnapshot)
            .where(
                AgentConfigSnapshot.tenant_id == tenant_id,
                AgentConfigSnapshot.agent_id == agent_id,
                AgentConfigSnapshot.id == snapshot_id,
            )
            .limit(1)
        )
        if snapshot is None:
            raise ValueError("Agent package source snapshot is unavailable.")
        return snapshot

    @staticmethod
    def _agent_icon_type(value: str | None) -> AgentIconType | None:
        return AgentIconType(value) if value else None


def is_agent_v2_graph(graph: Mapping[str, Any]) -> bool:
    return any(
        isinstance(node.get("data"), Mapping) and is_dify_agent_node_data(node["data"])
        for node in graph.get("nodes", [])
        if isinstance(node, Mapping)
    )
