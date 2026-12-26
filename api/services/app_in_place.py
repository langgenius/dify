"""Read what an in-place update of a workflow or chatflow keeps, and prove it has not moved before the write.

An in-place update saves an edited copy of the app's own package over its draft and keeps what the package does
not show: node accounts, secret variables, schedules and each private Agent's identity, session and history
(``services.workflow.kept_values``). It reads the draft before the import's transaction, since packaged files are
stored first; ``SavedApp.token`` covers every value read, and the write checks it again under the draft's row lock.

Invariant: an in-place update keeps only values that are still stored when it writes. If any of them changed in
between, the write raises DraftChangedError instead of saving an older value back.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from domain.workflow.agent_node import AGENT_NODE_JOB_DSL_KEY, AGENT_PACKAGE_REF_KEY, iter_agent_v2_nodes
from domain.workflow.http_keys import AUTHORIZATION_KEY, moved_steps
from libs.helper import generate_text_hash
from models import App
from models.agent import WorkflowAgentBindingType, WorkflowAgentNodeBinding
from models.agent_config_entities import WorkflowNodeJobConfig
from models.workflow import Workflow
from services.agent.package_store import AgentPackageExportSource
from services.workflow.agent_package_contracts import SavedWorkflowAgent
from services.workflow.kept_values import keep_hidden

_AGENT_BINDING_KEY: Final = "agent_binding"
_DATASET_IDS_KEY: Final = "dataset_ids"
# Node fields the package writes in its own form; the import rebuilds them, so they are compared as export shows them.
_PACKAGE_FORM_KEYS: Final = (_AGENT_BINDING_KEY, AGENT_NODE_JOB_DSL_KEY, _DATASET_IDS_KEY)


@dataclass(frozen=True)
class SavedApp:
    """The draft an in-place update starts from: as stored, as export showed it, and its private Agents by step."""

    saved_workflow: dict[str, Any] = field(repr=False)
    shown_app: Mapping[str, Any]
    agents: Mapping[str, AgentPackageExportSource]
    jobs: Mapping[str, WorkflowNodeJobConfig]
    token: str

    def workflow(self, sent_app: Mapping[str, Any]) -> dict[str, Any]:
        """The ``workflow`` section of the sent app, with every stored value export hid and the editor left as shown.

        An HTTP step in ``moved_steps`` keeps the sign-in it was sent with, so its saved key is gone.
        """
        sent = sent_app["workflow"]
        kept = keep_hidden(self.saved_workflow, self.shown_app["workflow"], dict(sent))
        moved = moved_steps(self.shown_app, sent_app)
        if not moved:
            return kept
        sent_data = {node["id"]: node["data"] for node in sent["graph"]["nodes"]}
        nodes = [
            {**node, "data": {**node["data"], AUTHORIZATION_KEY: sent_data[node["id"]][AUTHORIZATION_KEY]}}
            if node["id"] in moved
            else node
            for node in kept["graph"]["nodes"]
        ]
        return {**kept, "graph": {**kept["graph"], "nodes": nodes}}

    def agents_by_package_ref(self, workflow: Mapping[str, Any]) -> dict[str, AgentPackageExportSource]:
        """The saved Agent of each package the sent ``workflow`` binds a known step to; the first step wins."""
        found: dict[str, AgentPackageExportSource] = {}
        for node_id, ref in _package_refs(workflow):
            if node_id in self.agents:
                found.setdefault(ref, self.agents[node_id])
        return found

    def saved_agents(self) -> dict[str, SavedWorkflowAgent]:
        return {
            node_id: SavedWorkflowAgent(soul=agent.soul, node_job=self.jobs[node_id])
            for node_id, agent in self.agents.items()
        }


def _package_refs(workflow: Mapping[str, Any]) -> list[tuple[str, str]]:
    """Each step id with the Agent package its binding names, for steps that name one."""
    graph = workflow.get("graph")
    nodes = graph.get("nodes") if isinstance(graph, Mapping) else None
    found: list[tuple[str, str]] = []
    for node in nodes if isinstance(nodes, list) else []:
        data = node.get("data") if isinstance(node, Mapping) else None
        binding = data.get(_AGENT_BINDING_KEY) if isinstance(data, Mapping) else None
        ref = binding.get(AGENT_PACKAGE_REF_KEY) if isinstance(binding, Mapping) else None
        if isinstance(ref, str):
            found.append((str(node.get("id")), ref))
    return found


def kept_values_token(session: Session, draft: Workflow, *, lock_app: bool = False) -> str:
    """Changes when any value an in-place update keeps changes: the app's name, icon and description, the stored
    draft, secrets included, and each Agent step's binding, version and job. ``draft_token`` leaves out all but the
    draft, its secret values too.

    ``lock_app`` holds the app's row until the transaction ends. Precondition: the caller has the draft's row lock.
    """
    settings = select(
        App.name, App.description, App.icon_type, App.icon, App.icon_background, App.use_icon_as_answer_icon
    ).where(App.id == draft.app_id, App.tenant_id == draft.tenant_id)
    app = session.execute(settings.with_for_update() if lock_app else settings).one()
    bindings = session.scalars(
        select(WorkflowAgentNodeBinding)
        .where(
            WorkflowAgentNodeBinding.tenant_id == draft.tenant_id,
            WorkflowAgentNodeBinding.workflow_id == draft.id,
            WorkflowAgentNodeBinding.workflow_version == draft.version,
        )
        .order_by(WorkflowAgentNodeBinding.node_id)
    )
    agents = [
        [
            binding.node_id,
            binding.binding_type,
            binding.agent_id,
            binding.current_snapshot_id,
            binding.node_job_config_dict,
        ]
        for binding in bindings
    ]
    return generate_text_hash(
        json.dumps([list(app), draft.to_dict(include_secret=True), agents], sort_keys=True, default=str)
    )


def read_saved_app(session: Session, app: App) -> SavedApp:
    """The app's draft as an in-place update needs it, read in ``session`` without writing.

    Precondition: ``app`` is a workflow or chatflow with a draft. ``shown_app`` is built with the options the
    editable folder's export uses, so it equals what the editor was given.
    """
    # app_dsl_service imports this module, so its export code is imported here.
    from repositories.workflow.agent_package_export import read_workflow_agent_package_source
    from services.agent.dsl_entities import parse_agent_node_graph
    from services.app_dsl_service import AppDslService

    workflow = AppDslService._load_export_workflow(app, workflow_id=None, session=session)
    export: dict[str, Any] = {}
    AppDslService._append_workflow_export_data(
        export_data=export,
        app_model=app,
        include_secret=False,
        session=session,
        preserve_agent_bindings=True,
        for_editing=True,
        workflow=workflow,
    )
    shown: dict[str, Any] = export["workflow"]
    saved: dict[str, Any] = copy.deepcopy(dict(workflow.to_dict(include_secret=True)))
    shown_nodes = {node["id"]: node["data"] for node in shown["graph"]["nodes"]}
    for node in saved["graph"]["nodes"]:
        shown_data = shown_nodes.get(node["id"], {})
        node["data"].update({key: copy.deepcopy(shown_data[key]) for key in _PACKAGE_FORM_KEYS if key in shown_data})
    without_agent = {node_id for node_id, data in iter_agent_v2_nodes(shown["graph"]) if _AGENT_BINDING_KEY not in data}
    graph = workflow.graph_dict
    with_agents = {**graph, "nodes": [node for node in graph["nodes"] if node["id"] not in without_agent]}
    source = read_workflow_agent_package_source(
        session, workflow=workflow, graph=parse_agent_node_graph(with_agents), include_assets=True
    )
    return SavedApp(
        saved_workflow=saved,
        shown_app=export,
        # Assets are included, so every source is a full export source.
        agents={
            binding.node_id: package
            for binding in source.bindings
            # A standalone Agent is not the step's own: its secrets and accounts never go to an Agent that replaces it.
            if binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT
            and isinstance(package := source.packages[binding.source_key], AgentPackageExportSource)
        },
        jobs={binding.node_id: binding.node_job for binding in source.bindings},
        token=kept_values_token(session, workflow),
    )
