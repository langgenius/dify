from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.agent.publish_visibility import workflow_callable_active_snapshot_filter
from core.agent.workflow_references import (
    extract_workflow_node_output_selectors,
    workflow_previous_node_output_refs_from_selectors,
)
from core.workflow.graph_topology import WorkflowGraphTopology, parse_workflow_graph
from domain.workflow.agent_node import iter_agent_v2_nodes
from graphon.enums import BuiltinNodeTypes, ErrorStrategy
from models.agent import (
    Agent,
    AgentConfigSnapshot,
    AgentKind,
    AgentScope,
    AgentStatus,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import (
    AgentFileRefConfig,
    AgentHumanContactConfig,
    AgentSoulConfig,
    WorkflowNodeJobConfig,
    WorkflowPreviousNodeOutputRef,
)
from models.external_agent import ExternalAgentHead
from models.model import UploadFile
from models.workflow import Workflow
from services.agent.knowledge_datasets import list_missing_tenant_knowledge_dataset_ids
from services.external_agents.workflow_runtime import ExternalGraphBinding, ExternalNodeJob, is_external_node

from .entities import DifyAgentNodeData


class WorkflowAgentNodeValidationError(ValueError):
    """Raised when a Workflow Agent v2 node cannot be executed or published."""


class UnavailableRosterAgentError(WorkflowAgentNodeValidationError):
    """The selected native roster Agent no longer has a callable release."""


def retains_draft_roster_binding(
    workflow: Workflow,
    node_id: str,
    reference: object,
    binding: WorkflowAgentNodeBinding,
) -> bool:
    """Match an exact existing native draft binding, never a client-supplied availability flag.

    A roster selection may omit the server-owned snapshot. An echoed snapshot must
    agree with the binding. External nodes share the roster enum but have no native snapshot.
    """
    return (
        workflow.version == binding.workflow_version == Workflow.VERSION_DRAFT
        and binding.tenant_id == workflow.tenant_id
        and binding.app_id == workflow.app_id
        and binding.workflow_id == workflow.id
        and binding.node_id == node_id
        and binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT
        and bool(binding.agent_id and binding.current_snapshot_id)
        and binding.binding_epoch is None
        and not binding.external_job_config
        and binding.original_reference is None
        and isinstance(reference, Mapping)
        and reference.get("binding_type") == WorkflowAgentBindingType.ROSTER_AGENT.value
        and reference.get("agent_id") == binding.agent_id
        and reference.get("current_snapshot_id") in (None, binding.current_snapshot_id)
    )


class WorkflowAgentNodeValidator:
    """Validate Agent v2 workflow nodes against graph topology and persisted bindings."""

    _LOCKED_AGENT_SOUL_KEYS = frozenset(
        {
            "agent_soul",
            "soul",
            "prompt",
            "system_prompt",
            "skills",
            "files",
            "tools",
            "dify_tools",
            "cli_tools",
            "knowledge",
            "env",
            "environment",
            "sandbox",
            "sandbox_provider",
            "memory",
            "memory_strategy",
            "model",
            "app_features",
            "app_variables",
            "misc_legacy",
        }
    )
    _SUPPORTED_HUMAN_CONTACT_CHANNELS = frozenset({"email", "slack", "web_app", "webapp", "chat"})
    _AGENTIC_TOOL_CONFIG_KEYS = ("agentic_mode", "agenticMode", "agentic")
    _MANUAL_TOOL_AGENTIC_STATES = frozenset({"manual", "expert", "expert_zone", "exited"})
    _DENIED_PERMISSION_STATUSES = frozenset({"unauthorized", "denied", "forbidden", "invalid", "unavailable"})

    @classmethod
    def validate_draft_workflow(cls, *, session: Session, workflow: Workflow) -> None:
        cls._validate_workflow(
            session=session,
            workflow=workflow,
            require_binding=False,
            require_agent_model=False,
            validate_previous_node_topology=False,
        )

    @classmethod
    def validate_published_workflow(cls, *, session: Session, workflow: Workflow) -> None:
        cls._validate_workflow(
            session=session,
            workflow=workflow,
            require_binding=True,
            require_agent_model=True,
            validate_previous_node_topology=True,
        )

    @classmethod
    def _validate_workflow(
        cls,
        *,
        session: Session,
        workflow: Workflow,
        require_binding: bool,
        require_agent_model: bool,
        validate_previous_node_topology: bool,
    ) -> None:
        graph = parse_workflow_graph(workflow.graph_dict)
        topology = _WorkflowGraphTopology.from_graph(graph) if validate_previous_node_topology else None
        cls._validate_external_nodes(
            session=session, workflow=workflow, require_binding=require_binding, topology=topology
        )
        for node_id, node_data in cls.iter_agent_v2_nodes(graph):
            cls._validate_node_schema(node_id=node_id, node_data=node_data)
            binding = cls._find_binding(
                session=session,
                tenant_id=workflow.tenant_id,
                app_id=workflow.app_id,
                workflow_id=workflow.id,
                workflow_version=workflow.version,
                node_id=node_id,
            )
            if binding is None:
                if require_binding:
                    raise WorkflowAgentNodeValidationError(
                        f"Workflow Agent node {node_id} requires a binding before publishing."
                    )
                continue
            if (
                require_binding
                and node_data.get("error_strategy") == ErrorStrategy.DEFAULT_VALUE
                and WorkflowNodeJobConfig.model_validate(binding.node_job_config_dict).output_routes.enabled
            ):
                raise WorkflowAgentNodeValidationError(
                    "Output routes do not support the node-level default-value error strategy."
                )
            try:
                cls.validate_binding(
                    session=session,
                    binding=binding,
                    topology=topology,
                    require_agent_model=require_agent_model,
                )
            except UnavailableRosterAgentError:
                if require_binding or not retains_draft_roster_binding(
                    workflow, node_id, node_data.get("agent_binding"), binding
                ):
                    raise
                # The source is unavailable, but task edits still need the usual job checks.
                cls.validate_node_job(
                    session=session,
                    binding=binding,
                    node_job=WorkflowNodeJobConfig.model_validate(binding.node_job_config_dict),
                    topology=topology,
                )

        if require_binding:
            for node_id, node_data in cls.iter_tool_nodes(graph):
                cls._validate_tool_node_agentic_mode(node_id=node_id, node_data=node_data)

    @classmethod
    def _validate_external_nodes(
        cls, *, session: Session, workflow: Workflow, require_binding: bool, topology: _WorkflowGraphTopology | None
    ) -> None:
        from adapters.external_agents.workflow_node import ExternalAgentNodeData

        nodes = workflow.graph_dict.get("nodes", [])
        if not isinstance(nodes, list):
            return
        for node in nodes:
            data = node.get("data") if isinstance(node, Mapping) else None
            if isinstance(data, Mapping) and is_external_node(data):
                node_id = node.get("id")
                if not isinstance(node_id, str):
                    raise WorkflowAgentNodeValidationError("External node identity is missing.")
                ExternalAgentNodeData.model_validate(data)
                job = ExternalNodeJob.parse_graph(data)
                binding = cls._find_binding(
                    session=session,
                    tenant_id=workflow.tenant_id,
                    app_id=workflow.app_id,
                    workflow_id=workflow.id,
                    workflow_version=workflow.version,
                    node_id=node_id,
                )
                if binding is None:
                    if require_binding:
                        raise WorkflowAgentNodeValidationError(f"External node {node_id} requires an agent binding.")
                else:
                    graph_binding = ExternalGraphBinding(agent_id=binding.agent_id, binding_epoch=binding.binding_epoch)
                    if require_binding:
                        job.validate_for_publish(graph_binding)
                    if binding.current_snapshot_id is not None or not binding.external_job_config:
                        raise WorkflowAgentNodeValidationError("External nodes cannot use Native config snapshots.")
                    if ExternalNodeJob.model_validate(binding.external_job_config) != job:
                        raise WorkflowAgentNodeValidationError(
                            "The persisted external node job does not match the graph."
                        )
                    agent = session.scalar(
                        select(Agent.id).where(
                            Agent.id == binding.agent_id,
                            Agent.tenant_id == workflow.tenant_id,
                            Agent.agent_kind == AgentKind.EXTERNAL_A2A,
                            Agent.status == AgentStatus.ACTIVE,
                        )
                    )
                    head = session.scalar(
                        select(ExternalAgentHead).where(
                            ExternalAgentHead.agent_id == binding.agent_id,
                            ExternalAgentHead.tenant_id == workflow.tenant_id,
                            ExternalAgentHead.deleted_at.is_(None),
                        )
                    )
                    if require_binding and (
                        agent is None or head is None or not head.enabled or not head.active_connection_revision_id
                    ):
                        raise WorkflowAgentNodeValidationError("The selected external agent is unavailable.")
                if topology is not None:
                    for selector in extract_workflow_node_output_selectors(job.agent_task):
                        if not topology.has_node(selector[0]) or not topology.is_upstream(
                            source_node_id=selector[0], target_node_id=node_id
                        ):
                            raise WorkflowAgentNodeValidationError(
                                "An external Task references an unavailable upstream node."
                            )

    @classmethod
    def validate_binding(
        cls,
        *,
        session: Session,
        binding: WorkflowAgentNodeBinding,
        topology: _WorkflowGraphTopology | None = None,
        require_agent_model: bool = True,
    ) -> None:
        """Validate binding ownership, publication state, Agent Soul, and node-job references."""

        if binding.agent_id is None:
            raise WorkflowAgentNodeValidationError(f"Workflow Agent node {binding.node_id} is missing agent binding.")

        agent_stmt = select(Agent).where(
            Agent.tenant_id == binding.tenant_id,
            Agent.id == binding.agent_id,
        )
        if binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT:
            agent_stmt = agent_stmt.where(
                Agent.scope == AgentScope.ROSTER,
                Agent.status == AgentStatus.ACTIVE,
                Agent.agent_kind == AgentKind.DIFY_AGENT,
                workflow_callable_active_snapshot_filter(),
            )
        agent = session.scalar(agent_stmt.limit(1))
        if agent is None or agent.status == AgentStatus.ARCHIVED:
            if binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT:
                raise UnavailableRosterAgentError(
                    f"Workflow Agent node {binding.node_id} references an unavailable or unpublished roster agent."
                )
            raise WorkflowAgentNodeValidationError(
                f"Workflow Agent node {binding.node_id} references an unavailable agent."
            )

        snapshot_id = (
            agent.active_config_snapshot_id
            if binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT
            else binding.current_snapshot_id
        )
        if snapshot_id is None:
            raise WorkflowAgentNodeValidationError(
                f"Workflow Agent node {binding.node_id} is missing config snapshot binding."
            )

        snapshot = session.scalar(
            select(AgentConfigSnapshot)
            .where(
                AgentConfigSnapshot.tenant_id == binding.tenant_id,
                AgentConfigSnapshot.agent_id == agent.id,
                AgentConfigSnapshot.id == snapshot_id,
            )
            .limit(1)
        )
        if snapshot is None:
            raise WorkflowAgentNodeValidationError(
                f"Workflow Agent node {binding.node_id} references a missing config snapshot."
            )

        agent_soul = AgentSoulConfig.model_validate(snapshot.config_snapshot_dict)
        if require_agent_model and agent_soul.model is None:
            raise WorkflowAgentNodeValidationError(
                f"Workflow Agent node {binding.node_id} requires Agent Soul model config."
            )
        cls._validate_agent_soul_env(binding=binding, agent_soul=agent_soul)
        cls._validate_agent_soul_tools(binding=binding, agent_soul=agent_soul)
        cls._validate_agent_soul_knowledge(session=session, binding=binding, agent_soul=agent_soul)
        node_job = WorkflowNodeJobConfig.model_validate(binding.node_job_config_dict)
        if require_agent_model:
            node_job.output_routes.validate_for_execution()
        cls.validate_node_job(session=session, binding=binding, node_job=node_job, topology=topology)

    @classmethod
    def validate_node_job_fields(cls, *, node_id: str, node_job: WorkflowNodeJobConfig) -> None:
        """The rules of a node job that need nothing but the job itself."""
        cls._validate_locked_agent_soul_not_overridden(node_id=node_id, node_job=node_job)
        names = [output.name for output in node_job.declared_outputs]
        repeated = next((name for name in names if names.count(name) > 1), None)
        if repeated is not None:
            raise WorkflowAgentNodeValidationError(
                f"Workflow Agent node {node_id} has duplicate output name {repeated}."
            )
        for ref in node_job.previous_node_output_refs:
            selector = cls.selector_from_ref(ref)
            if selector is None:
                raise WorkflowAgentNodeValidationError(
                    f"Workflow Agent node {node_id} has invalid previous node output ref."
                )
            if len(selector) < 2:
                raise WorkflowAgentNodeValidationError(
                    f"Workflow Agent node {node_id} has incomplete previous node output ref."
                )
        for human_ref in node_job.human_contacts:
            cls._validate_human_ref_fields(node_id=node_id, human_ref=human_ref)

    @classmethod
    def validate_node_job(
        cls,
        *,
        session: Session,
        binding: WorkflowAgentNodeBinding,
        node_job: WorkflowNodeJobConfig,
        topology: _WorkflowGraphTopology | None = None,
    ) -> None:
        cls.validate_node_job_fields(node_id=binding.node_id, node_job=node_job)

        for output in node_job.declared_outputs:
            # Stage 4 §4.3: declared output carries a single optional check, gated by
            # ``check.enabled``. Only enabled checks need their benchmark file resolved.
            if output.check is not None and output.check.enabled and output.check.benchmark_file_ref is not None:
                cls._validate_file_ref(
                    session=session,
                    binding=binding,
                    file_ref=output.check.benchmark_file_ref,
                    ref_context=f"output {output.name} benchmark file",
                )

        route_refs = (
            workflow_previous_node_output_refs_from_selectors(
                extract_workflow_node_output_selectors("\n".join(route.name for route in node_job.output_routes.routes))
            )
            if node_job.output_routes.enabled
            else []
        )
        for ref in [*node_job.previous_node_output_refs, *route_refs]:
            selector = cls.selector_from_ref(ref)
            if topology is None or selector is None:
                continue
            source_node_id = selector[0]
            if not topology.has_node(source_node_id):
                raise WorkflowAgentNodeValidationError(
                    f"Workflow Agent node {binding.node_id} references missing previous node {source_node_id}."
                )
            if not topology.is_upstream(source_node_id=source_node_id, target_node_id=binding.node_id):
                raise WorkflowAgentNodeValidationError(
                    f"Workflow Agent node {binding.node_id} references non-upstream previous node {source_node_id}."
                )

        for human_ref in node_job.human_contacts:
            cls._validate_human_ref_scope(binding=binding, human_ref=human_ref)

        file_refs = node_job.metadata.file_refs
        if isinstance(file_refs, list):
            for file_ref in file_refs:
                cls._validate_file_ref(
                    session=session,
                    binding=binding,
                    file_ref=file_ref,
                    ref_context="metadata file ref",
                )

    @staticmethod
    def iter_agent_v2_nodes(graph_dict: Mapping[str, Any]) -> Iterator[tuple[str, Mapping[str, Any]]]:
        return iter_agent_v2_nodes(graph_dict)

    @staticmethod
    def iter_tool_nodes(graph_dict: Mapping[str, Any]) -> Iterator[tuple[str, Mapping[str, Any]]]:
        nodes = graph_dict.get("nodes")
        if not isinstance(nodes, list):
            return
        for node in nodes:
            if not isinstance(node, Mapping):
                continue
            node_id = node.get("id")
            node_data = node.get("data")
            if not isinstance(node_id, str) or not isinstance(node_data, Mapping):
                continue
            if node_data.get("type") == BuiltinNodeTypes.TOOL:
                yield node_id, node_data

    @staticmethod
    def selector_from_ref(ref: WorkflowPreviousNodeOutputRef) -> list[str] | None:
        for key in ("selector", "variable_selector", "value_selector"):
            value = ref.get(key)
            if isinstance(value, list) and all(isinstance(item, str) for item in value):
                return value
        node_id = ref.get("node_id")
        output_name = ref.get("output") or ref.get("name") or ref.get("variable") or ref.get("key")
        if isinstance(node_id, str) and isinstance(output_name, str):
            return [node_id, output_name]
        return None

    @staticmethod
    def _validate_node_schema(*, node_id: str, node_data: Mapping[str, Any]) -> None:
        try:
            DifyAgentNodeData.model_validate(node_data)
        except ValueError as exc:
            raise WorkflowAgentNodeValidationError(
                f"Workflow Agent node {node_id} has invalid Agent v2 node schema: {exc}"
            ) from exc

    @classmethod
    def _validate_locked_agent_soul_not_overridden(
        cls,
        *,
        node_id: str,
        node_job: WorkflowNodeJobConfig,
    ) -> None:
        forbidden_paths = cls._find_locked_agent_soul_paths(
            node_job.metadata.model_dump(mode="python", exclude_none=True)
        )
        if forbidden_paths:
            raise WorkflowAgentNodeValidationError(
                f"Workflow Agent node {node_id} cannot override locked Agent Soul fields: "
                f"{', '.join(sorted(forbidden_paths))}."
            )

    @classmethod
    def _find_locked_agent_soul_paths(cls, value: Any, *, path: str = "metadata") -> set[str]:
        if not isinstance(value, Mapping):
            return set()
        forbidden: set[str] = set()
        for key, item in value.items():
            key_text = str(key)
            if key_text in cls._LOCKED_AGENT_SOUL_KEYS:
                forbidden.add(f"{path}.{key_text}")
            forbidden.update(cls._find_locked_agent_soul_paths(item, path=f"{path}.{key_text}"))
        return forbidden

    @staticmethod
    def _human_contact_id(human_ref: AgentHumanContactConfig) -> object:
        return human_ref.get("contact_id") or human_ref.get("human_id") or human_ref.get("id")

    @classmethod
    def _validate_human_ref_fields(cls, *, node_id: str, human_ref: AgentHumanContactConfig) -> None:
        contact_id = cls._human_contact_id(human_ref)
        if not isinstance(contact_id, str) or not contact_id:
            raise WorkflowAgentNodeValidationError(f"Workflow Agent node {node_id} has invalid human contact ref.")

        channel = human_ref.get("channel") or human_ref.get("method") or human_ref.get("contact_method")
        if channel is not None and channel not in cls._SUPPORTED_HUMAN_CONTACT_CHANNELS:
            raise WorkflowAgentNodeValidationError(
                f"Workflow Agent node {node_id} references unsupported human contact channel {channel}."
            )

    @classmethod
    def _validate_human_ref_scope(
        cls, *, binding: WorkflowAgentNodeBinding, human_ref: AgentHumanContactConfig
    ) -> None:
        tenant_id = human_ref.get("tenant_id")
        if tenant_id is not None and tenant_id != binding.tenant_id:
            raise WorkflowAgentNodeValidationError(
                f"Workflow Agent node {binding.node_id} references out-of-scope human contact "
                f"{cls._human_contact_id(human_ref)}."
            )

    @classmethod
    def _validate_agent_soul_tools(
        cls,
        *,
        binding: WorkflowAgentNodeBinding,
        agent_soul: AgentSoulConfig,
    ) -> None:
        exposed_names: set[str] = set()
        for tool in agent_soul.tools.dify_tools:
            if not tool.enabled:
                continue
            # Provider-level entries (tool_name omitted = all tools of the
            # provider) are deduped per provider here; the names they expand to
            # are checked at runtime by the plugin tools builder.
            provider_key = tool.provider_id or f"{tool.plugin_id}/{tool.provider}"
            exposed_name = tool.tool_name or f"{provider_key}/*"
            if exposed_name in exposed_names:
                raise WorkflowAgentNodeValidationError(
                    f"Workflow Agent node {binding.node_id} has duplicate Dify Plugin Tool name {exposed_name}."
                )
            exposed_names.add(exposed_name)

        cli_tool_names: set[str] = set()
        for cli_tool in agent_soul.tools.cli_tools:
            if not cli_tool.enabled:
                continue
            if cls._permission_denied(cli_tool.model_dump(mode="python", exclude_none=True, exclude_defaults=True)):
                raise WorkflowAgentNodeValidationError(
                    f"Workflow Agent node {binding.node_id} has unauthorized CLI Tool config."
                )
            if cli_tool.pre_authorized is False:
                raise WorkflowAgentNodeValidationError(
                    f"Workflow Agent node {binding.node_id} has unauthorized CLI Tool config."
                )
            if cls._dangerous_cli_without_acknowledgement(cli_tool.model_dump(mode="python")):
                raise WorkflowAgentNodeValidationError(
                    f"Workflow Agent node {binding.node_id} has unacknowledged dangerous CLI Tool config."
                )
            name = cli_tool.get("name") or cli_tool.get("tool_name") or cli_tool.get("label")
            if not isinstance(name, str) or not name.strip():
                continue
            normalized_name = name.strip()
            if normalized_name in cli_tool_names:
                raise WorkflowAgentNodeValidationError(
                    f"Workflow Agent node {binding.node_id} has duplicate CLI Tool name {normalized_name}."
                )
            cli_tool_names.add(normalized_name)

    @classmethod
    def _validate_agent_soul_knowledge(
        cls,
        *,
        session: Session,
        binding: WorkflowAgentNodeBinding,
        agent_soul: AgentSoulConfig,
    ) -> None:
        """Validate knowledge set dataset rows against the publishing tenant."""
        missing_ids = list_missing_tenant_knowledge_dataset_ids(
            session=session,
            tenant_id=binding.tenant_id,
            agent_soul=agent_soul,
        )
        if missing_ids:
            raise WorkflowAgentNodeValidationError(
                f"Workflow Agent node {binding.node_id} references missing or out-of-scope knowledge datasets: "
                f"{', '.join(missing_ids)}."
            )

    @classmethod
    def _validate_agent_soul_env(
        cls,
        *,
        binding: WorkflowAgentNodeBinding,
        agent_soul: AgentSoulConfig,
    ) -> None:
        seen_names: set[str] = set()
        cls._validate_env_entries(
            binding=binding,
            seen_names=seen_names,
            variables=agent_soul.env.variables,
            secret_refs=agent_soul.env.secret_refs,
            label="agent",
        )
        for cli_tool in agent_soul.tools.cli_tools:
            if not cli_tool.enabled:
                continue
            name = cli_tool.get("name") or cli_tool.get("tool_name") or cli_tool.get("label") or "<unnamed>"
            cls._validate_env_entries(
                binding=binding,
                seen_names=seen_names,
                variables=cli_tool.env.variables,
                secret_refs=cli_tool.env.secret_refs,
                label=f"CLI Tool {name}",
            )

    @classmethod
    def _validate_env_entries(
        cls,
        *,
        binding: WorkflowAgentNodeBinding,
        seen_names: set[str],
        variables: list[Any],
        secret_refs: list[Any],
        label: str,
    ) -> None:
        for env_var in variables:
            name = cls._env_name(env_var)
            if not name:
                continue
            if name in seen_names:
                raise WorkflowAgentNodeValidationError(
                    f"Workflow Agent node {binding.node_id} has duplicate env/secret name {name}."
                )
            seen_names.add(name)
        for secret_ref in secret_refs:
            name = cls._env_name(secret_ref)
            if not name:
                continue
            if cls._permission_denied(secret_ref.model_dump(mode="python", exclude_none=True, exclude_defaults=True)):
                raise WorkflowAgentNodeValidationError(
                    f"Workflow Agent node {binding.node_id} has unauthorized secret reference {name} in {label}."
                )
            if name in seen_names:
                raise WorkflowAgentNodeValidationError(
                    f"Workflow Agent node {binding.node_id} has duplicate env/secret name {name}."
                )
            seen_names.add(name)

    @staticmethod
    def _env_name(value: Any) -> str | None:
        if hasattr(value, "get"):
            for key in ("name", "key", "env_name", "variable"):
                item = value.get(key)
                if isinstance(item, str) and item.strip():
                    return item.strip()
        return None

    @classmethod
    def _validate_tool_node_agentic_mode(cls, *, node_id: str, node_data: Mapping[str, Any]) -> None:
        agentic_config = cls._extract_tool_agentic_config(node_data)
        if agentic_config is None or agentic_config is False:
            return
        if agentic_config is True:
            raise WorkflowAgentNodeValidationError(
                f"Tool node {node_id} has incomplete agentic mode config for publishing."
            )
        if not isinstance(agentic_config, Mapping):
            raise WorkflowAgentNodeValidationError(f"Tool node {node_id} has invalid agentic mode config.")

        if agentic_config.get("enabled") is False:
            return
        if cls._permission_denied(agentic_config):
            raise WorkflowAgentNodeValidationError(f"Tool node {node_id} has unauthorized agentic mode config.")
        if agentic_config.get("complete") is False:
            raise WorkflowAgentNodeValidationError(
                f"Tool node {node_id} has incomplete agentic mode config for publishing."
            )

        state = agentic_config.get("state") or agentic_config.get("mode")
        if isinstance(state, str) and state in cls._MANUAL_TOOL_AGENTIC_STATES:
            return

        if cls._extract_agentic_parameter_draft(agentic_config) is None and not cls._tool_node_has_manual_parameters(
            node_data
        ):
            raise WorkflowAgentNodeValidationError(
                f"Tool node {node_id} has incomplete agentic mode config for publishing."
            )

    @classmethod
    def _extract_tool_agentic_config(cls, node_data: Mapping[str, Any]) -> object | None:
        for key in cls._AGENTIC_TOOL_CONFIG_KEYS:
            if key in node_data:
                return node_data[key]
        return None

    @staticmethod
    def _extract_agentic_parameter_draft(agentic_config: Mapping[str, Any]) -> Mapping[str, Any] | None:
        for key in ("parameter_draft", "parameters_draft", "draft_parameters", "inferred_parameters", "parameters"):
            value = agentic_config.get(key)
            if isinstance(value, Mapping) and value:
                return value
        return None

    @staticmethod
    def _tool_node_has_manual_parameters(node_data: Mapping[str, Any]) -> bool:
        for key in ("tool_parameters", "tool_configurations"):
            value = node_data.get(key)
            if isinstance(value, Mapping) and value:
                return True
        return False

    @classmethod
    def _permission_denied(cls, value: Mapping[str, Any]) -> bool:
        permission = value.get("permission")
        if isinstance(permission, Mapping):
            allowed = permission.get("allowed")
            if allowed is False:
                return True
            status = permission.get("status") or permission.get("state")
            if isinstance(status, str) and status in cls._DENIED_PERMISSION_STATUSES:
                return True
        status = value.get("permission_status") or value.get("authorization_status")
        return isinstance(status, str) and status in cls._DENIED_PERMISSION_STATUSES

    @staticmethod
    def _dangerous_cli_without_acknowledgement(value: Mapping[str, Any]) -> bool:
        dangerous = any(value.get(key) is True for key in ("dangerous", "dangerous_command", "requires_confirmation"))
        risk_level = value.get("risk_level")
        if isinstance(risk_level, str) and risk_level == "dangerous":
            dangerous = True
        if not dangerous:
            return False
        return not any(
            value.get(key) is True
            for key in ("dangerous_acknowledged", "dangerous_accepted", "risk_accepted", "approved")
        )

    @staticmethod
    def _validate_file_ref(
        *,
        session: Session,
        binding: WorkflowAgentNodeBinding,
        file_ref: AgentFileRefConfig,
        ref_context: str,
    ) -> None:
        tenant_id = file_ref.get("tenant_id")
        if tenant_id is not None and tenant_id != binding.tenant_id:
            raise WorkflowAgentNodeValidationError(
                f"Workflow Agent node {binding.node_id} references out-of-scope {ref_context}."
            )

        upload_file_id = (
            file_ref.get("upload_file_id") or file_ref.get("file_id") or file_ref.get("id") or file_ref.get("reference")
        )
        if upload_file_id is None and (file_ref.get("url") or file_ref.get("remote_url")):
            return
        if not isinstance(upload_file_id, str) or not upload_file_id:
            raise WorkflowAgentNodeValidationError(f"Workflow Agent node {binding.node_id} has invalid {ref_context}.")

        upload_file = session.scalar(
            select(UploadFile)
            .where(
                UploadFile.tenant_id == binding.tenant_id,
                UploadFile.id == upload_file_id,
            )
            .limit(1)
        )
        if upload_file is None:
            raise WorkflowAgentNodeValidationError(
                f"Workflow Agent node {binding.node_id} references missing or out-of-scope {ref_context}."
            )

    @staticmethod
    def _find_binding(
        *,
        session: Session,
        tenant_id: str,
        app_id: str,
        workflow_id: str,
        workflow_version: str,
        node_id: str,
    ) -> WorkflowAgentNodeBinding | None:
        return session.scalar(
            select(WorkflowAgentNodeBinding)
            .where(
                WorkflowAgentNodeBinding.tenant_id == tenant_id,
                WorkflowAgentNodeBinding.app_id == app_id,
                WorkflowAgentNodeBinding.workflow_id == workflow_id,
                WorkflowAgentNodeBinding.workflow_version == workflow_version,
                WorkflowAgentNodeBinding.node_id == node_id,
            )
            .limit(1)
        )


# Extracted to core/workflow/graph_topology.py (shared with the agent-composer
# candidates endpoint, ENG-615); kept as a private alias for existing call sites.
_WorkflowGraphTopology = WorkflowGraphTopology
