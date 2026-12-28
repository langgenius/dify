"""Project a single initiator decision and read only the accepted outcome of that execution."""

import json
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from core.human_input_v2.shared.values import TenantId
from core.workflow.nodes.human_input.enums import HumanInputFormStatus
from core.workflow.nodes.human_input_v2.entities import HumanInputNodeData, Initiator
from graphon.runtime import RuntimeState
from graphon.runtime.execution import ROOT_FRAME_ID
from graphon.runtime.ready_queue import StartTask
from repositories.human_input_v2.sqlalchemy_form_repository import SQLAlchemyFormRepository
from services.app_runtime import ApprovalOutcome, Publication, Run, UnsupportedWorkflowError

type CreateApproval = Callable[[Run, datetime, str, HumanInputNodeData], str]


def approval_graph(graph: str) -> tuple[Publication, str, HumanInputNodeData]:
    """Accept one static decision, with a distinct End per action and timeout. Keep delivery data in the host."""
    try:
        doc = json.loads(graph)
        nodes = doc["nodes"]
        (start,) = [n for n in nodes if n["data"]["type"] == "start"]
        (review,) = [n for n in nodes if n["data"]["type"] == "human-input"]
        ends = [n for n in nodes if n["data"]["type"] == "end"]
        data = HumanInputNodeData.model_validate_json(json.dumps(review["data"]))
        root, node = start["id"], review["id"]
        actions = {a.id for a in data.user_actions}
        handles = actions | {"__timeout"}
        if (
            not 1 <= len(actions) <= 4
            or "__timeout" in actions
            or len(nodes) != 2 + len(ends)
            or len(ends) != len(handles)
            or len({n["id"] for n in nodes}) != len(nodes)
            or any(not isinstance(n["id"], str) or not n["id"] or len(n["id"]) > 128 for n in nodes)
            or data.message_template.body.count("{{#url#}}") != 1
            or start["data"].get("variables")
            or review["data"].get("version") != "2"
            or data.inputs
            or "{{" in data.form_content
            or len(data.form_content.encode()) > 16384
            or data.debug_mode.enabled
            or data.recipients_spec != [Initiator()]
            or not 1 <= data.timeout <= 365
            or review["data"].get("error_strategy")
            or review["data"].get("retry_config", {}).get("retry_enabled")
        ):
            raise ValueError
        links = [e for e in doc["edges"] if e["source"] == node]
        if (
            len(doc["edges"]) != len(links) + 1
            or len(links) != len(handles)
            or not any(e["source"] == root and e["target"] == node for e in doc["edges"])
            or {e["sourceHandle"] for e in links} != handles
            or {e["target"] for e in links} != {n["id"] for n in ends}
        ):
            raise ValueError
        projected = [
            {"id": root, "data": {"type": "start", "title": "Start", "variables": []}},
            {"id": node, "data": {"type": "human-input", "title": data.title, "version": "2"}},
        ]
        for end in ends:
            outputs = end["data"]["outputs"]
            if not outputs or any(
                o["value_selector"]
                not in ([node, "__action_id"], [node, "__action_value"], [node, "__rendered_content"])
                for o in outputs
            ):
                raise ValueError
            projected.append(
                {
                    "id": end["id"],
                    "data": {
                        "type": "end",
                        "title": "End",
                        "outputs": [
                            {"variable": o["variable"], "value_selector": o["value_selector"]} for o in outputs
                        ],
                    },
                }
            )
        edges = [
            {"source": root, "target": node},
            *[{"source": node, "target": e["target"], "sourceHandle": e["sourceHandle"]} for e in links],
        ]
        dsl = json.dumps(
            {"kind": "graph", "graph": {"nodes": projected, "edges": edges}}, sort_keys=True, allow_nan=False
        ).encode()
        if len(dsl) > 1 << 20:
            raise ValueError
        return Publication(dsl, {}), node, data
    except (ValueError, KeyError, TypeError, AttributeError):
        raise UnsupportedWorkflowError("Unsupported initiator approval graph") from None


def approval_execution(state: RuntimeState, node_id: str) -> str:
    """Only a single deferred reentry of the published root approval can request a form."""
    tasks = state.take_deferred_ready_tasks()
    if (
        state.node_run_steps != 2
        or tasks != [StartTask(frame_id=ROOT_FRAME_ID, node_id=node_id)]
        or state.ready_queue.qsize()
    ):
        raise UnsupportedWorkflowError("Invalid approval queue")
    state.defer_ready_task(tasks[0])
    execution = state.graph_execution.node_executions.get((ROOT_FRAME_ID, node_id))
    if not execution or str(UUID(execution.execution_id)) != execution.execution_id:
        raise UnsupportedWorkflowError("Missing approval execution")
    return execution.execution_id


def settled_approval(session: Session, run: Run, node_id: str, execution_id: str, form_id: str) -> ApprovalOutcome:
    """Read the exact run-bound submission or persisted timeout. Waiting and expired forms cannot be claimed."""
    form = SQLAlchemyFormRepository(session, TenantId(run.revision.tenant_id), run.revision.app_id).get_form(
        run.run_id, execution_id
    )
    if not form or form.id != form_id:
        raise UnsupportedWorkflowError("Approval unavailable")
    content = form.resolved_form.legacy_form_content
    if form.status == HumanInputFormStatus.TIMEOUT:
        return ApprovalOutcome(
            node_id, execution_id, content, timeout_unix=int(form.expiration_time.replace(tzinfo=UTC).timestamp())
        )
    if form.status != HumanInputFormStatus.SUBMITTED or not form.submission:
        raise UnsupportedWorkflowError("Approval not settled")
    selected = form.submission.selected_action_id
    action = next(a for a in form.resolved_form.actions if a.id == selected)
    return ApprovalOutcome(node_id, execution_id, content, action.id, action.title)
