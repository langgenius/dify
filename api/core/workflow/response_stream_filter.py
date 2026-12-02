"""Dify response stream filter.

Extends graphon's ``ResponseStreamFilter`` with the fallback for
non-streamed variables (langgenius/dify#46034, same underlying failure as
#44141).

Graphon's frame-based filter treats a lone empty final chunk
(``chunk=""``, ``is_final=True``) as the complete content of a variable
segment: its variable readers only fall back to the variable pool when
the segment produced no stream events at all. A non-streamed variable
(e.g. a Workflow-as-Tool output with ``stream=false``) arrives as exactly
one such empty final marker, so the pool fallback is skipped, the Answer
node streams nothing for that segment, and the chat-messages SSE response
is empty even though the workflow run record holds the correct value.

The template-stream subclass below keeps graphon's behavior except for
that one case: when a closed variable stream emitted no content, the
value is read from the variable pool and emitted as the segment's chunk.
Streamed variables and genuinely empty values are unaffected.
"""

from typing import override

from graphon.engine.filter import ResponseStreamFilter
from graphon.engine.filter.builtin.response_stream.template_stream import (
    _ResponseSession,
    _TemplateStream,
)
from graphon.engine.filter.protocol import EngineEventFilterContext
from graphon.engine_events.base import EngineEvent
from graphon.engine_events.frame import FrameStartedEvent
from graphon.engine_events.node import NodeRunStreamChunkEvent
from graphon.nodes.base.template import VariableSegment
from graphon.runtime.runtime_state import GraphProtocol
from graphon.runtime.runtime_state_protocol import ReadOnlyVariablePool


class _DifyTemplateStream(_TemplateStream):
    """Template stream with the non-streamed variable fallback.

    Postconditions: identical to ``_TemplateStream`` except that a
    variable segment whose closed stream carried no content additionally
    emits one chunk event holding the variable pool value (when the pool
    holds a non-empty value for the selector).
    """

    @override
    def _read_root_variable_chunks(
        self,
        segment: VariableSegment,
        session: _ResponseSession,
        *,
        graph: GraphProtocol,
        variable_pool: ReadOnlyVariablePool,
    ) -> tuple[list[NodeRunStreamChunkEvent], bool]:
        events, is_complete = super()._read_root_variable_chunks(
            segment, session, graph=graph, variable_pool=variable_pool
        )
        if not is_complete:
            return events, is_complete

        selector = tuple(segment.selector)
        if not self.stream_buffers.is_closed(selector):
            return events, is_complete

        buffered_events = self.stream_buffers.events.get(selector) or []
        if any(event.chunk for event in buffered_events):
            return events, is_complete

        value = variable_pool.get(segment.selector)
        if value is None or not value.markdown:
            return events, is_complete

        source_selector_prefix = segment.selector[0] if segment.selector else ""
        output_node_id = (
            source_selector_prefix
            if source_selector_prefix in graph.nodes
            else session.node_id
        )
        events.append(
            self._create_stream_chunk_event(
                node_id=output_node_id,
                execution_id=self._get_or_create_execution_id(output_node_id),
                selector=segment.selector,
                chunk=value.markdown,
                is_final=session.index == len(session.template.segments) - 1,
                graph=graph,
            )
        )
        return events, is_complete

    @override
    def _read_child_variable_chunks(
        self,
        segment: VariableSegment,
        session: _ResponseSession,
        *,
        graph: GraphProtocol,
        variable_pool: ReadOnlyVariablePool,
    ) -> tuple[list[NodeRunStreamChunkEvent], bool]:
        events, is_complete = super()._read_child_variable_chunks(
            segment, session, graph=graph, variable_pool=variable_pool
        )
        if not is_complete:
            return events, is_complete

        source = session.segment_streams.get(session.index)
        if source is None or not source.closed:
            return events, is_complete
        if any(event.chunk for event in source.events):
            return events, is_complete

        value = variable_pool.get(segment.selector)
        if value is None or not value.markdown:
            return events, is_complete

        node_id = (
            segment.selector[0]
            if segment.selector and segment.selector[0] in graph.nodes
            else session.node_id
        )
        event = self._create_stream_chunk_event(
            node_id,
            self._get_or_create_execution_id(node_id),
            segment.selector,
            value.markdown,
            session.index == len(session.template.segments) - 1,
            graph=graph,
        )
        events.append(self._create_child_response_chunk(event, session, graph=graph))
        return events, is_complete


class DifyResponseStreamFilter(ResponseStreamFilter):
    """Response stream filter using the Dify template stream in every frame."""

    @override
    def initialize(self, context: EngineEventFilterContext) -> None:
        super().initialize(context)
        self._adopt_template_streams()

    @override
    def loads(self, data: str) -> None:
        super().loads(data)
        self._adopt_template_streams()

    @override
    def _start_frame_session(self, event: FrameStartedEvent) -> list[EngineEvent]:
        output = super()._start_frame_session(event)
        self._adopt_template_streams()
        return output

    def _adopt_template_streams(self) -> None:
        for session in self._frame_sessions.values():
            stream = session._template_stream
            if isinstance(stream, _DifyTemplateStream):
                continue
            adopted = _DifyTemplateStream(
                frame_id=stream.frame_id,
                container_id=stream.container_id,
            )
            adopted.__dict__.update(stream.__dict__)
            session._template_stream = adopted
