from collections import deque
from collections.abc import Iterable
from typing import Any

from graphon.engine.filter import ResponseStreamFilter
from graphon.engine.filter.builtin.response_stream.frame_session import (
    _FrameSession,
    _LegacyPathState,
    _ReachabilityState,
)
from graphon.engine.filter.builtin.response_stream.ids import EdgeID, NodeID
from graphon.engine.filter.builtin.response_stream.reachability import _EdgeDecision
from graphon.engine_events import EngineEvent, GraphEdgeSkippedEvent, NodeRunStreamChunkEvent
from graphon.enums import BuiltinNodeTypes, ErrorStrategy, NodeExecutionType
from graphon.file.runtime import use_workflow_file_runtime
from graphon.nodes.base.node import Node


class DifyResponseStreamFilter(ResponseStreamFilter):
    def on_event(self, event: EngineEvent) -> Iterable[EngineEvent]:
        self._ensure_initialized()
        with use_workflow_file_runtime(self._file_runtime):
            if isinstance(event, NodeRunStreamChunkEvent) and event.chunk:
                session = self._frame_sessions.get(event.frame_id)
                if session is not None:
                    node = self._node(session, event.node_id)
                    selector = tuple(event.selector)
                    if (
                        node is not None
                        and self._can_stream(node, "source")
                        and selector in session._referenced_selectors
                    ):
                        for edge_id in self._success_edges(session, node.id):
                            self._handle_streaming_success_edge(session, edge_id, selector, node)

            elif isinstance(event, GraphEdgeSkippedEvent):
                session = self._frame_sessions.get(event.frame_id)
                if session is not None and (edge := session.graph.edges.get(event.edge_id)) is not None:
                    node = self._node(session, edge.tail)
                    if (
                        node is not None
                        and edge.source_handle == "source"
                        and self._can_stream(node, edge.source_handle)
                    ):
                        self._discard_response_sessions_for(session, node.id, EdgeID(event.edge_id))

        return super().on_event(event)

    @staticmethod
    def _node(session: _FrameSession, node_id: str) -> Node[Any] | None:
        node = session.graph.nodes.get(node_id)
        return node if isinstance(node, Node) else None

    @staticmethod
    def _can_stream(source_node: Node[Any], source_handle: str) -> bool:
        output_routes = getattr(source_node.node_data, "agent_output_routes", None)
        return (
            source_node.error_strategy == ErrorStrategy.FAIL_BRANCH
            and source_node.execution_type == NodeExecutionType.BRANCH
            and type(source_node).execution_type != NodeExecutionType.BRANCH
            and not (source_node.node_type == BuiltinNodeTypes.AGENT and getattr(output_routes, "enabled", False))
            and source_handle == "source"
        )

    @staticmethod
    def _success_edges(session: _FrameSession, node_id: str) -> list[EdgeID]:
        return [
            EdgeID(edge.id)
            for edge in session.graph.get_outgoing_edges(node_id)
            if edge.source_handle == "source"
        ]

    @staticmethod
    def _handle_streaming_success_edge(
        session: _FrameSession,
        edge_id: EdgeID,
        selector: tuple[str, ...],
        source_node: Node[Any],
    ) -> None:
        gating_state = session._gating_state
        for response_node_id in sorted(session._response_node_ids):
            referenced_selectors = session._get_referenced_selectors(response_node_id)
            if selector not in referenced_selectors or source_node.blocks_variable_output(referenced_selectors):
                continue

            if isinstance(gating_state, _LegacyPathState):
                paths = gating_state.paths_by_response.get(response_node_id)
                if paths is None:
                    continue
                has_reachable_path = False
                for path in paths:
                    path.remove_edge(edge_id)
                    if path.is_empty():
                        has_reachable_path = True
                if has_reachable_path:
                    session._activate_or_queue_session(response_node_id)
            elif isinstance(gating_state, _ReachabilityState):
                if gating_state.first_edge_decisions.get(edge_id) is _EdgeDecision.SKIPPED:
                    continue
                reachability = gating_state.reachability_by_response.get(response_node_id)
                if reachability is None:
                    continue
                reachability._blocking_edge_ids.discard(edge_id)
                if reachability.advance_from_edge(edge_id):
                    session._activate_or_queue_session(response_node_id)

    @staticmethod
    def _discard_response_sessions_for(
        session: _FrameSession,
        node_id: str,
        edge_id: EdgeID,
    ) -> None:
        response_node_ids: set[NodeID] = {
            response_node_id
            for response_node_id in session._response_node_ids
            if any(selector[0] == node_id for selector in session._get_referenced_selectors(response_node_id))
        }
        gating_state = session._gating_state
        if isinstance(gating_state, _ReachabilityState):
            for response_node_id in response_node_ids:
                reachability = gating_state.reachability_by_response.get(response_node_id)
                if reachability is not None:
                    reachability._blocking_edge_ids.add(edge_id)

        for response_node_id in response_node_ids:
            if (reply := session._replies.pop(response_node_id, None)) is not None:
                reply.events.clear()
                reply.finished = True
            session._completed_sessions.pop(response_node_id, None)

        response_node_id_strs = set[str](response_node_ids)
        active = session._active_session
        if active is not None and active.node_id in response_node_id_strs:
            session._active_session = None
        session._waiting_sessions = deque(
            waiting_session
            for waiting_session in session._waiting_sessions
            if waiting_session.node_id not in response_node_id_strs
        )
        if session._active_session is None and session._waiting_sessions:
            session._active_session = session._waiting_sessions.popleft()
        if session._active_session is not None:
            session._try_flush()
