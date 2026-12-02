import json
from dataclasses import dataclass
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from core.app.entities.app_invoke_entities import (
    AdvancedChatAppGenerateEntity,
    InvokeFrom,
    UserFrom,
    WorkflowAppGenerateEntity,
)
from core.workflow.response_stream_filter import DifyResponseStreamFilter
from graphon.engine.filter import ResponseStreamFilter
from models.model import AppMode
from repositories.entities.workflow_execution import WorkflowExecutionTiming
from services.external_agents.contracts import EXTERNAL_AGENT_WAIT_TYPE


# Wrapper types for `WorkflowAppGenerateEntity` and
# `AdvancedChatAppGenerateEntity`. These wrappers enable type discrimination
# and correct reconstruction of the entity field during (de)serialization.
class _WorkflowGenerateEntityWrapper(BaseModel):
    type: Literal[AppMode.WORKFLOW] = AppMode.WORKFLOW
    entity: WorkflowAppGenerateEntity

    @model_validator(mode="before")
    @classmethod
    def normalize_legacy_identity(cls, value: Any) -> Any:
        """Preserve the previous runner role for snapshots written before explicit identity."""
        if isinstance(value, dict) and isinstance(entity := value.get("entity"), dict) and "user_from" not in entity:
            invoke_from = InvokeFrom(entity["invoke_from"])
            # Single-node debugging previously forced DEBUGGER before resolving the role.
            if entity.get("single_iteration_run") or entity.get("single_loop_run"):
                invoke_from = InvokeFrom.DEBUGGER
            user_from = UserFrom.ACCOUNT if invoke_from.runs_as_account() else UserFrom.END_USER
            return {**value, "entity": {**entity, "user_from": user_from}}
        return value


class _AdvancedChatAppGenerateEntityWrapper(BaseModel):
    type: Literal[AppMode.ADVANCED_CHAT] = AppMode.ADVANCED_CHAT
    entity: AdvancedChatAppGenerateEntity


type _GenerateEntityUnion = Annotated[
    _WorkflowGenerateEntityWrapper | _AdvancedChatAppGenerateEntityWrapper,
    Field(discriminator="type"),
]


def _upgrade_legacy_external_wait_reason(reason: object) -> object:
    """Translate a complete Graphon 0.8 BYOA pause reason to the upstream schema.

    Input comes from the persisted pause-reason list. Only the exact legacy
    shape gets a Dify wait type and a renamed execution ID. Current reasons,
    other pause kinds, and invalid records pass through for Graphon to validate.
    """
    if not isinstance(reason, dict):
        return reason
    match reason:
        case {
            "TYPE": "external_wait",
            "wait_id": str(wait_id),
            "node_id": str(node_id),
            "node_title": str(node_title),
            "execution_id": str(execution_id),
            "frame_id": str(frame_id),
            **extra,
        } if not extra and wait_id and node_id and execution_id and frame_id:
            return {
                "TYPE": "external_wait",
                "wait_type": EXTERNAL_AGENT_WAIT_TYPE,
                "wait_id": wait_id,
                "node_id": node_id,
                "node_title": node_title,
                "node_execution_id": execution_id,
                "frame_id": frame_id,
            }
        case _:
            return reason


def _upgrade_legacy_external_waits(serialized_state: str) -> str:
    """Read the 0.8 pause list inside RuntimeState v3 and GraphExecution v2.

    The input is the runtime JSON string from a resume envelope. Graphon owns
    validation of the restored snapshot. Return the original bytes unless at
    least one legacy reason changed, with no writes to the stored checkpoint.
    """
    if "external_wait" not in serialized_state:
        return serialized_state
    try:
        runtime = json.loads(serialized_state)
        if not isinstance(runtime, dict) or runtime.get("version") != "3.0":
            return serialized_state
        graph_state = runtime.get("graph_execution")
        if not isinstance(graph_state, str):
            return serialized_state
        execution = json.loads(graph_state)
    except ValueError:
        # Preserve the existing restore boundary for validation errors.
        return serialized_state
    if not isinstance(execution, dict) or execution.get("version") != "2.0":
        return serialized_state
    reasons = execution.get("pause_reasons")
    if not isinstance(reasons, list):
        return serialized_state
    upgraded = [_upgrade_legacy_external_wait_reason(reason) for reason in reasons]
    if upgraded == reasons:
        return serialized_state
    execution["pause_reasons"] = upgraded
    runtime["graph_execution"] = json.dumps(execution, separators=(",", ":"))
    return json.dumps(runtime, separators=(",", ":"))


class WorkflowResumptionContext(BaseModel):
    """WorkflowResumptionContext captures all state necessary for resumption."""

    version: Literal["1"] = "1"

    # Only workflow / chatflow could be paused.
    generate_entity: _GenerateEntityUnion
    serialized_graph_runtime_state: str
    elapsed_time: float = Field(default=0.0, ge=0, allow_inf_nan=False)
    # Optional so that a workflow run paused before this field existed still
    # loads: it just degrades to fresh-filter behavior on resume for that one
    # stale run.
    serialized_response_stream_filter_state: str | None = None

    def dumps(self) -> str:
        return self.model_dump_json()

    @classmethod
    def loads(cls, value: str) -> Self:
        """Load an envelope and prepare its runtime JSON for the current reader.

        The input is persisted pause data. The returned envelope contains the
        restored timing and any in-memory wait-reason migration. Storage and
        response-filter checkpoints are left untouched.
        """
        state = cls.model_validate_json(value)
        state.serialized_graph_runtime_state = _upgrade_legacy_external_waits(state.serialized_graph_runtime_state)
        state.generate_entity.entity.workflow_execution_timing = WorkflowExecutionTiming(
            elapsed_time=state.elapsed_time,
        )
        return state

    def get_generate_entity(self) -> WorkflowAppGenerateEntity | AdvancedChatAppGenerateEntity:
        return self.generate_entity.entity

    def get_response_stream_filter(self) -> ResponseStreamFilter:
        response_stream_filter = DifyResponseStreamFilter()
        if self.serialized_response_stream_filter_state is not None:
            response_stream_filter.loads(self.serialized_response_stream_filter_state)
        return response_stream_filter


@dataclass(frozen=True)
class PauseStateLayerConfig:
    """Persistence configuration for resumable workflow runs."""

    session_factory: Engine | sessionmaker[Session]
    state_owner_user_id: str
