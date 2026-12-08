import json
from collections.abc import Iterable, Iterator
from typing import override

from pydantic import BaseModel, TypeAdapter

from graphon.entities import WorkflowStartReason
from graphon.enums import BuiltinNodeTypes, NodeExecutionType, WorkflowNodeExecutionMetadataKey
from graphon.filters import GraphEventFilterContext, ResponseStreamFilter
from graphon.graph_engine.filters.response_stream import ResponseStreamFilterState
from graphon.graph_events import (
    GraphEngineEvent,
    GraphRunStartedEvent,
    NodeRunExceptionEvent,
    NodeRunFailedEvent,
    NodeRunIterationFailedEvent,
    NodeRunIterationSucceededEvent,
    NodeRunRetryEvent,
    NodeRunStreamChunkEvent,
    NodeRunSucceededEvent,
)
from graphon.nodes.answer.answer_node import AnswerNode
from graphon.nodes.base.template import VariableSegment
from graphon.nodes.end.end_node import EndNode

type _Selector = tuple[str, ...]


class _IterationText(BaseModel):
    index: int
    selector: _Selector
    text: str


_iteration_text_adapter = TypeAdapter(dict[str, list[_IterationText]])
_ITERATION_TEXT_CHECKPOINT_KEY = "dify_pending_iteration_text"


class DifyResponseStreamFilter(ResponseStreamFilter):
    """Adapt container replies to Graphon 0.7's root response stream."""

    def __init__(self) -> None:
        super().__init__()
        self._iteration_text: dict[str, dict[_Selector, _IterationText]] = {}
        self._streamed_sources: dict[str, set[_Selector]] = {}
        self._displayed_legacy_selectors: set[_Selector] = set()

    @override
    def initialize(self, context: GraphEventFilterContext) -> None:
        super().initialize(context)
        graph = context.graph
        reachable: set[str] = set()
        pending = [graph.root_node.id]
        while pending:
            node_id = pending.pop()
            if node_id not in reachable:
                reachable.add(node_id)
                pending.extend(edge.head for edge in graph.get_outgoing_edges(node_id))

        self._root_iterations = {
            node_id for node_id in reachable if graph.nodes[node_id].node_type == BuiltinNodeTypes.ITERATION
        }
        self._outer_selectors = {
            tuple(segment.selector)
            for node_id in reachable
            if isinstance(node := graph.nodes[node_id], AnswerNode | EndNode)
            and node.execution_type == NodeExecutionType.RESPONSE
            for segment in node.get_streaming_template().segments
            if isinstance(segment, VariableSegment) and len(segment.selector) == 2
        }
        self._streamed_sources.clear()

    @override
    def on_event(self, event: GraphEngineEvent) -> Iterable[GraphEngineEvent]:
        if isinstance(event, NodeRunStreamChunkEvent) and (event.in_loop_id or event.in_iteration_id):
            # Dify publishes completed inner Answers separately. Child chunks
            # must never close a shared selector in the root stream.
            selector = tuple(event.selector)
            if event.in_iteration_id in self._root_iterations and selector in self._outer_selectors:
                self._streamed_sources.setdefault(event.id, set()).add(selector)
            return ()

        if isinstance(event, NodeRunSucceededEvent):
            selectors = self._streamed_sources.pop(event.id, ())
            if selectors and (iteration_id := event.in_iteration_id) is not None:
                self._remember_iteration_text(event, iteration_id, selectors)
        elif isinstance(event, NodeRunFailedEvent | NodeRunExceptionEvent | NodeRunRetryEvent):
            self._streamed_sources.pop(event.id, None)
        elif isinstance(event, NodeRunIterationSucceededEvent) and event.node_id in self._root_iterations:
            return self._finish_iteration(event)
        elif isinstance(event, NodeRunIterationFailedEvent):
            self._iteration_text.pop(event.node_id, None)
        elif isinstance(event, GraphRunStartedEvent) and event.reason == WorkflowStartReason.INITIAL:
            self._iteration_text.clear()
            self._displayed_legacy_selectors.clear()

        return super().on_event(event)

    def _remember_iteration_text(
        self, event: NodeRunSucceededEvent, iteration_id: str, selectors: Iterable[_Selector]
    ) -> None:
        index = event.node_run_result.metadata.get(WorkflowNodeExecutionMetadataKey.ITERATION_INDEX)
        if not isinstance(index, int):
            return

        for selector in selectors:
            source_id, name = selector
            output = event.node_run_result.outputs.get(name)
            if source_id != event.node_id or not isinstance(output, str):
                continue

            texts = self._iteration_text.setdefault(iteration_id, {})
            previous = texts.get(selector)
            # Parallel iterations can finish out of order.
            if previous is None or index >= previous.index:
                texts[selector] = _IterationText(index=index, selector=selector, text=output)

    def _finish_iteration(self, event: NodeRunIterationSucceededEvent) -> Iterator[GraphEngineEvent]:
        # Loop values already live in the parent pool. Iteration uses isolated
        # pools, so project referenced child text once on completion.
        yield from super().on_event(event)
        for reply in self._iteration_text.pop(event.node_id, {}).values():
            if reply.selector not in self._outer_selectors or reply.selector in self._displayed_legacy_selectors:
                continue
            yield from super().on_event(
                NodeRunStreamChunkEvent(
                    id=event.id,
                    node_id=event.node_id,
                    node_type=event.node_type,
                    selector=reply.selector,
                    chunk=reply.text,
                    is_final=True,
                )
            )

    @override
    def dumps(self) -> str:
        graphon_checkpoint = super().dumps()
        if not self._iteration_text:
            return graphon_checkpoint

        # Keep Graphon's checkpoint readable by Graphon 0.7. Dify needs the
        # pending text until the container finishes, including across a pause.
        checkpoint = json.loads(graphon_checkpoint)
        checkpoint[_ITERATION_TEXT_CHECKPOINT_KEY] = _iteration_text_adapter.dump_python(
            {iteration_id: list(texts.values()) for iteration_id, texts in self._iteration_text.items()},
            mode="json",
        )
        return json.dumps(checkpoint)

    @override
    def loads(self, data: str) -> None:
        pending = _iteration_text_adapter.validate_python(json.loads(data).get(_ITERATION_TEXT_CHECKPOINT_KEY, {}))
        iteration_text = {
            iteration_id: {reply.selector: reply for reply in texts} for iteration_id, texts in pending.items()
        }

        # Graphon 0.7 checkpoints can already contain child chunks. Migrate
        # unread buffers while keeping root buffers and displayed text intact.
        state = ResponseStreamFilterState.model_validate_json(data)
        positions = {position.selector: position.position for position in state.stream_positions}
        unread_child_selectors: set[_Selector] = set()
        displayed_child_selectors: set[_Selector] = set()
        for buffer in state.stream_buffers:
            if not buffer.events or any(not (event.in_loop_id or event.in_iteration_id) for event in buffer.events):
                continue
            selector = buffer.selector
            if positions.get(selector, 0):
                displayed_child_selectors.add(selector)
                continue

            unread_child_selectors.add(selector)
            last = buffer.events[-1]
            if last.in_iteration_id and last.is_final:
                index = last.node_run_result.metadata.get(WorkflowNodeExecutionMetadataKey.ITERATION_INDEX)
                if isinstance(index, int):
                    replies = iteration_text.setdefault(last.in_iteration_id, {})
                    replies.setdefault(
                        selector,
                        _IterationText(index=index, selector=selector, text="".join(e.chunk for e in buffer.events)),
                    )

        if unread_child_selectors:
            state.stream_buffers = [
                buffer for buffer in state.stream_buffers if buffer.selector not in unread_child_selectors
            ]
            state.stream_positions = [
                position for position in state.stream_positions if position.selector not in unread_child_selectors
            ]
            state.closed_streams = [
                selector for selector in state.closed_streams if selector not in unread_child_selectors
            ]
            data = state.model_dump_json()

        super().loads(data)
        self._iteration_text = iteration_text
        self._displayed_legacy_selectors = displayed_child_selectors
