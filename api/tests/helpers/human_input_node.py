"""Dify-owned Human Input v2 node; services are supplied through its runtime port.

Only the generic graphon node/event contracts are used. Dify form semantics do
not pass through HITLCallback. Keep v1 registrations and published runs intact.
"""

from __future__ import annotations

from collections.abc import Generator, Mapping, Sequence
from typing import assert_never, override

from dify_runner_core.nodes.human_input import Expired, FormOutcome, TimedOut, Waiting, run_form

from core.workflow.nodes.human_input.enums import HumanInputFormStatus
from core.workflow.nodes.human_input.session_binding import default_session_binding
from core.workflow.nodes.human_input_v2.entities import (
    HUMAN_INPUT_V2_VERSION,
    DebugModeConfig,
    DynamicEmail,
    HumanInputNodeData,
    MessageTemplateConfig,
)
from core.workflow.nodes.human_input_v2.events import (
    NodeRunHumanInputV2FormFilledEvent,
    NodeRunHumanInputV2FormRequiredEvent,
    NodeRunHumanInputV2FormTimeoutEvent,
)
from core.workflow.nodes.human_input_v2.runtime import HumanInputRuntime
from factories.human_input_v2_form_presentation import render_filled_content
from graphon.engine_events import NodeEvent
from graphon.enums import BuiltinNodeTypes, NodeExecutionType
from graphon.node_events import NodeEventPayload
from graphon.nodes.base.node import Node
from graphon.nodes.base.variable_template_parser import VariableTemplateParser
from graphon.runtime.init_params import InitParams
from graphon.runtime.runtime_state import RuntimeState


class HumanInputNode(Node[HumanInputNodeData]):
    node_type = BuiltinNodeTypes.HUMAN_INPUT
    execution_type = NodeExecutionType.BRANCH

    def __init__(
        self,
        node_id: str,
        data: HumanInputNodeData,
        *,
        init_params: InitParams,
        runtime_state: RuntimeState,
        human_input_runtime: HumanInputRuntime,
    ) -> None:
        super().__init__(
            node_id=node_id,
            data=data,
            init_params=init_params,
            runtime_state=runtime_state,
        )
        self._human_input_runtime = human_input_runtime

    @classmethod
    @override
    def version(cls) -> str:
        return HUMAN_INPUT_V2_VERSION

    @classmethod
    @override
    def get_default_config(cls, filters: Mapping[str, object] | None = None) -> Mapping[str, object]:
        """Return a v2 draft with the standard message template and no recipient choice."""
        node_data = HumanInputNodeData(
            recipients_spec=[],
            message_template=MessageTemplateConfig.default_template(),
            debug_mode=DebugModeConfig(channels=()),
        )
        return {"type": cls.node_type, "config": node_data.model_dump(mode="json")}

    @override
    def _run(self) -> Generator[NodeEventPayload | NodeEvent]:
        """Consume persisted form outcomes; only completion events select edges."""
        yield from run_form(self._prepare_outcome, self.runtime_state.graph_execution.abort)

    def _prepare_outcome(self) -> FormOutcome:
        """Prepare or reload this execution's form and project its frozen fields. Delivery errors propagate."""
        prepared = self._human_input_runtime.prepare_form(
            node_execution_id=self.execution_id,
            node_data=self.node_data,
            variable_pool=self.runtime_state.variable_pool,
        )

        form = prepared.form
        resolved = form.resolved_form
        match form.status:
            case HumanInputFormStatus.WAITING:
                # Keep the live Dify presentation separate from graphon's persisted
                # pause reason, which carries only the reference needed to resume.
                return Waiting(
                    presentation=NodeRunHumanInputV2FormRequiredEvent(
                        id=self.execution_id,
                        node_id=self.id,
                        node_type=self.node_type,
                        node_version=self.version(),
                        prepared_form=prepared,
                    ),
                    session_id=default_session_binding.issue_session_id_for_form(
                        node_version=self.version(), form_id=form.id
                    ),
                    title=resolved.title,
                )
            case HumanInputFormStatus.SUBMITTED:
                submission = form.submission
                assert submission is not None, "Submitted form must contain its accepted submission"
                action = next(action for action in resolved.actions if action.id == submission.selected_action_id)
                inputs = submission.normalized_submission_data
                content = render_filled_content(resolved, inputs)
                return NodeRunHumanInputV2FormFilledEvent(
                    id=self.execution_id,
                    node_id=self.id,
                    node_type=self.node_type,
                    node_version=self.version(),
                    form_id=form.id,
                    node_title=resolved.title,
                    action_id=action.id,
                    action_text=action.title,
                    submitted_data=inputs,
                    rendered_content=content,
                )
            case HumanInputFormStatus.TIMEOUT:
                return TimedOut(
                    presentation=NodeRunHumanInputV2FormTimeoutEvent(
                        id=self.execution_id,
                        node_id=self.id,
                        node_type=self.node_type,
                        node_version=self.version(),
                        form_id=form.id,
                        node_title=resolved.title,
                        expiration_time=form.expiration_time,
                    ),
                    content=resolved.legacy_form_content,
                )
            case HumanInputFormStatus.EXPIRED:
                # A node failure can take an error branch. Global expiration must
                # stop the graph itself, without dispatching a completion event.
                return Expired(form.id)
            case _:
                assert_never(form.status)

    @classmethod
    @override
    def _extract_variable_selector_to_variable_mapping(
        cls,
        *,
        graph_config: Mapping[str, object],
        node_id: str,
        node_data: HumanInputNodeData,
    ) -> Mapping[str, Sequence[str]]:
        """Expose all authoring dependencies to single-node debug execution.

        Include Form Content, input defaults/select options, Dynamic Email,
        and Message template subject/body selectors. Output slots and Request
        URL are not upstream variables. Preserve complete selectors, including
        nested paths. Recipient resolution and rendering still belong to the
        runtime; extracting dependencies must not invoke either operation.
        """
        selectors: list[Sequence[str]] = []
        for template in (node_data.form_content, node_data.message_template.subject, node_data.message_template.body):
            selectors.extend(
                item.value_selector for item in VariableTemplateParser(template).extract_variable_selectors()
            )
        for form_input in node_data.inputs:
            selectors.extend(form_input.extract_variable_selectors())
        for recipient in node_data.recipients_spec:
            if isinstance(recipient, DynamicEmail):
                selectors.append(recipient.selector)
        return {f"{node_id}.#{'.'.join(selector)}#": tuple(selector) for selector in selectors}
