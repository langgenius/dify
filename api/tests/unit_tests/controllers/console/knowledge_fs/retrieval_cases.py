"""Requests the Retrieval routes are checked with: queries, research tasks and both event streams.

Each case is replayed against the recorded baseline; the stream cases also record the headers,
the body and whether the upstream stream was closed.
"""

from __future__ import annotations

from pydantic import JsonValue

from services.knowledge_fs.errors import KnowledgeFSQueryImageError
from tests.helpers.unit.knowledge_fs_console import REMOTE_ERRORS
from tests.helpers.unit.knowledge_fs_console_engines import StreamScript
from tests.helpers.unit.knowledge_fs_console_routes import RouteCase, standard_cases
from tests.unit_tests.controllers.console.knowledge_fs.route_samples import SPACE_PATH, bodies, replies

_SPACE_RULE = "/knowledge-fs/spaces/<string:control_space_id>"
RESOURCES: tuple[tuple[str, str], ...] = (
    ("KnowledgeFSSpaceQueriesApi", f"{_SPACE_RULE}/queries"),
    ("KnowledgeFSSpaceQueryAdmissionApi", f"{_SPACE_RULE}/queries/admission"),
    ("KnowledgeFSSpaceResearchTasksApi", f"{_SPACE_RULE}/research-tasks"),
    ("KnowledgeFSSpaceResearchTaskPlanApi", f"{_SPACE_RULE}/research-tasks/plan"),
    ("KnowledgeFSSpaceResearchTaskApi", f"{_SPACE_RULE}/research-tasks/<string:task_id>"),
    ("KnowledgeFSSpaceResearchTaskPartialsApi", f"{_SPACE_RULE}/research-tasks/<string:task_id>/partials"),
    ("KnowledgeFSSpaceQueryStreamCapabilityApi", f"{_SPACE_RULE}/query-stream-capability"),
    ("KnowledgeFSTaskStreamCapabilityApi", "/knowledge-fs/tasks/<string:task_id>/stream-capability"),
    ("KnowledgeFSQueryStreamProxyApi", "/knowledge-fs/query-stream"),
    ("KnowledgeFSResearchTaskStreamProxyApi", "/knowledge-fs/research-tasks/<string:task_id>/events"),
)

TASK = f"{SPACE_PATH}/research-tasks/task-1"
QUERY_STREAM = "/console/api/knowledge-fs/query-stream"
RESEARCH_EVENTS = "/console/api/knowledge-fs/research-tasks/task-1/events"

# name, method, path, request body model, query, remote reply model
_ROUTES: tuple[tuple[str, str, str, str | None, dict[str, str] | None, str | None], ...] = (
    ("queries", "POST", f"{SPACE_PATH}/queries", "KnowledgeFSQueryCreatePayload", None, None),
    ("query_admission", "POST", f"{SPACE_PATH}/queries/admission", "KnowledgeFSQueryCreatePayload", None, None),
    (
        "research_list",
        "GET",
        f"{SPACE_PATH}/research-tasks",
        None,
        {"cursor": "c-1"},
        "KnowledgeFSResearchTaskListResponse",
    ),
    (
        "research_create",
        "POST",
        f"{SPACE_PATH}/research-tasks",
        "KnowledgeFSResearchTaskCreatePayload",
        None,
        "KnowledgeFSResearchTaskResponse",
    ),
    (
        "research_plan",
        "POST",
        f"{SPACE_PATH}/research-tasks/plan",
        "KnowledgeFSResearchTaskPlanPayload",
        None,
        "KnowledgeFSResearchTaskPlanResponse",
    ),
    ("research_get", "GET", TASK, None, None, "KnowledgeFSResearchTaskResponse"),
    ("research_cancel", "DELETE", TASK, None, None, "KnowledgeFSResearchTaskResponse"),
    (
        "research_partials",
        "GET",
        f"{TASK}/partials",
        None,
        {"cursor": "c-1", "limit": "5"},
        "KnowledgeFSResearchTaskPartialListResponse",
    ),
    ("query_stream_capability", "POST", f"{SPACE_PATH}/query-stream-capability", None, None, None),
    (
        "task_stream_capability",
        "POST",
        "/console/api/knowledge-fs/tasks/task-1/stream-capability",
        "KnowledgeFSStreamCapabilityPayload",
        None,
        None,
    ),
)

# Query-image refusals, by the code the image check raises.
_IMAGE_FAILURES = {
    code: (lambda code=code: KnowledgeFSQueryImageError(code, f"refused: {code}"))
    for code in (
        "QUERY_IMAGE_NOT_FOUND",
        "QUERY_IMAGE_COUNT_EXCEEDED",
        "QUERY_IMAGE_TOO_LARGE",
        "QUERY_IMAGE_TOTAL_TOO_LARGE",
        "QUERY_IMAGE_MIME_UNSUPPORTED",
    )
}

CASES: dict[str, RouteCase] = {}
for _name, _method, _path, _body_model, _query, _reply_model in _ROUTES:
    _bodies: list[JsonValue] = bodies(_body_model) if _body_model else [None]
    _replies: list[JsonValue] = replies(_reply_model) if _reply_model else []
    _base = RouteCase(_method, _path, _bodies[0], query=_query, replies=tuple(_replies[:1]) * 3)
    CASES.update(standard_cases(_name, _base, replies=_replies, bodies=_bodies[1:]))
    if _body_model is not None:
        for _code, _failure in _IMAGE_FAILURES.items():
            CASES[f"{_name}/images/{_code}"] = RouteCase(
                _method, _path, _bodies[0], query=_query, engine={"images.validate": _failure}
            )

# -- Event streams --------------------------------------------------------------------------------
_GOOD = (("Authorization", "Bearer cap-token"), ("X-Trace-ID", "trace-9"))
_HEADERS: dict[str, tuple[tuple[str, str], ...]] = {
    "good": _GOOD,
    "no_auth": (("X-Trace-ID", "trace-9"),),
    "basic": (("Authorization", "Basic abc"), ("X-Trace-ID", "trace-9")),
    "empty_token": (("Authorization", "Bearer "), ("X-Trace-ID", "trace-9")),
    "space_token": (("Authorization", "Bearer a b"), ("X-Trace-ID", "trace-9")),
    "long_token": (("Authorization", "Bearer " + "t" * 20000), ("X-Trace-ID", "trace-9")),
    "no_trace": (("Authorization", "Bearer cap-token"),),
    "long_trace": (("Authorization", "Bearer cap-token"), ("X-Trace-ID", "t" * 400)),
    "lower_bearer": (("Authorization", "bearer cap-token"), ("X-Trace-ID", "trace-9")),
}
_STREAMS: dict[str, StreamScript] = {
    "ok": StreamScript(),
    "ok_headers": StreamScript(
        headers=(("Content-Type", "text/event-stream; charset=utf-8"), ("Cache-Control", "private"))
    ),
    "upstream_400": StreamScript(
        status=400, headers=(("content-type", "application/json"),), chunks=(b'{"error":"x"}',)
    ),
    "upstream_503": StreamScript(status=503, headers=(), chunks=(b"down",)),
    "empty": StreamScript(chunks=()),
}
_EVENT_QUERIES: dict[str, dict[str, str] | None] = {
    "min": {"knowledgeSpaceId": "ks-1"},
    "full": {"knowledgeSpaceId": "ks-1", "cursor": "c", "limit": "5"},
    "snake": {"knowledge_space_id": "ks-1"},
    "none": None,
    "bad_limit": {"knowledgeSpaceId": "ks-1", "limit": "0"},
    "extra": {"knowledgeSpaceId": "ks-1", "x": "1"},
    "empty_cursor": {"knowledgeSpaceId": "ks-1", "cursor": ""},
    "long_space": {"knowledgeSpaceId": "k" * 300},
}

for _index, _admitted in enumerate(bodies("KnowledgeFSAdmittedQueryRequest")):
    for _header_label, _headers in _HEADERS.items():
        for _stream_label, _stream in _STREAMS.items():
            CASES[f"query_stream/b{_index}/{_header_label}/{_stream_label}"] = RouteCase(
                "POST", QUERY_STREAM, _admitted, headers=_headers, stream=_stream
            )
_ADMITTED = bodies("KnowledgeFSAdmittedQueryRequest")[0]
CASES["query_stream/disabled"] = RouteCase(
    "POST", QUERY_STREAM, _ADMITTED, headers=_GOOD, enabled=False, stream=StreamScript()
)
CASES["query_stream/raw_invalid"] = RouteCase("POST", QUERY_STREAM, raw="{x", headers=_GOOD, stream=StreamScript())
CASES["query_stream/raw_list"] = RouteCase("POST", QUERY_STREAM, raw="[1]", headers=_GOOD, stream=StreamScript())
CASES["query_stream/empty_body"] = RouteCase("POST", QUERY_STREAM, {}, headers=_GOOD, stream=StreamScript())
for _query_label, _event_query in _EVENT_QUERIES.items():
    for _header_label, _headers in _HEADERS.items():
        for _stream_label, _stream in _STREAMS.items():
            CASES[f"research_events/{_query_label}/{_header_label}/{_stream_label}"] = RouteCase(
                "GET", RESEARCH_EVENTS, query=_event_query, headers=_headers, stream=_stream
            )
CASES["research_events/disabled"] = RouteCase(
    "GET", RESEARCH_EVENTS, query={"knowledgeSpaceId": "ks-1"}, headers=_GOOD, enabled=False, stream=StreamScript()
)
for _label, _error in REMOTE_ERRORS.items():
    CASES[f"query_stream/remote/{_label}"] = RouteCase(
        "POST", QUERY_STREAM, _ADMITTED, headers=_GOOD, remote_error=_error, stream=StreamScript()
    )
    CASES[f"research_events/remote/{_label}"] = RouteCase(
        "GET",
        RESEARCH_EVENTS,
        query={"knowledgeSpaceId": "ks-1"},
        headers=_GOOD,
        remote_error=_error,
        stream=StreamScript(),
    )
