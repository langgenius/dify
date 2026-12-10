"""The console requests of Source imports recorded in ``fixtures/source_imports_console_baseline.json``.

The table imports nothing of the Source imports slice, so it replays on the commit the slice
started from. Retry and asynchronous import read the workflow and the Source before they write,
so their scenarios script every reply in order and fail each step.
"""

from __future__ import annotations

from pydantic import JsonValue

from tests.helpers.unit.knowledge_fs_console import REMOTE_ERRORS
from tests.helpers.unit.knowledge_fs_console_routes import IDEMPOTENCY, RouteCase, standard_cases
from tests.unit_tests.controllers.console.knowledge_fs import sources_cases as sc
from tests.unit_tests.controllers.console.knowledge_fs.route_samples import SPACE_PATH, bodies, replies

# The resources these cases reach: class name and URL rule.
RESOURCES: tuple[tuple[str, str], ...] = (
    (
        "KnowledgeFSSpaceSourceCrawlPreviewApi",
        "/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/crawl-preview",
    ),
    (
        "KnowledgeFSSpaceSourceCrawlImportApi",
        "/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/crawl-import",
    ),
    (
        "KnowledgeFSSpaceSourceWorkflowImportApi",
        "/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/workflow-imports",
    ),
    ("KnowledgeFSSourceWorkflowApi", "/knowledge-fs/spaces/<string:control_space_id>/source-workflows/<string:run_id>"),
    (
        "KnowledgeFSSourceWorkflowCancelApi",
        "/knowledge-fs/spaces/<string:control_space_id>/source-workflows/<string:run_id>/cancel",
    ),
    (
        "KnowledgeFSSourceWorkflowRetryApi",
        "/knowledge-fs/spaces/<string:control_space_id>/source-workflows/<string:run_id>/retry",
    ),
    (
        "KnowledgeFSSourceWorkflowPagesApi",
        "/knowledge-fs/spaces/<string:control_space_id>/source-workflows/<string:run_id>/pages",
    ),
    (
        "KnowledgeFSSourceWorkflowSelectionApi",
        "/knowledge-fs/spaces/<string:control_space_id>/source-workflows/<string:run_id>/selection",
    ),
    (
        "KnowledgeFSSourceAsyncImportApi",
        "/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/async-import",
    ),
    (
        "KnowledgeFSSpaceSourcePagesApi",
        "/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/pages",
    ),
    (
        "KnowledgeFSSpaceSourcePageImportApi",
        "/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/import",
    ),
    (
        "KnowledgeFSSpaceSourceFilesApi",
        "/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/files",
    ),
    (
        "KnowledgeFSSpaceSourceFileImportApi",
        "/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/import-files",
    ),
)
SOURCE = f"{SPACE_PATH}/sources/src-1"
RUN = f"{SPACE_PATH}/source-workflows/run-1"
WORKFLOW = "KnowledgeFSSourceWorkflowResponse"

# name, method, path, body model, query, reply model, idempotent
_ROUTES: tuple[tuple[str, str, str, str | None, dict[str, str] | None, str, bool], ...] = (
    ("crawl_preview", "POST", f"{SOURCE}/crawl-preview", None, None, WORKFLOW, True),
    ("crawl_import", "POST", f"{SOURCE}/crawl-import", "KnowledgeFSCrawlImportPayload", None, WORKFLOW, True),
    (
        "workflow_import",
        "POST",
        f"{SOURCE}/workflow-imports",
        "KnowledgeFSSourceWorkflowImportPayload",
        None,
        WORKFLOW,
        True,
    ),
    ("workflow_get", "GET", RUN, None, None, WORKFLOW, False),
    ("workflow_cancel", "POST", f"{RUN}/cancel", "KnowledgeFSSourceWorkflowCancelPayload", None, WORKFLOW, False),
    (
        "workflow_pages",
        "GET",
        f"{RUN}/pages",
        None,
        {"cursor": "c-1", "limit": "20"},
        "KnowledgeFSCrawlPreviewPageListResponse",
        False,
    ),
    ("workflow_selection", "POST", f"{RUN}/selection", "KnowledgeFSCrawlPreviewSelectionPayload", None, WORKFLOW, True),
    (
        "source_pages",
        "GET",
        f"{SOURCE}/pages",
        None,
        {"cursor": "c-1", "limit": "20", "parentId": "p-1", "view": "tree"},
        "KnowledgeFSSourcePagesResponse",
        False,
    ),
    (
        "source_page_import",
        "POST",
        f"{SOURCE}/import",
        "KnowledgeFSSourceImportPagesPayload",
        None,
        "KnowledgeFSSourceImportResponse",
        False,
    ),
    (
        "source_file_import",
        "POST",
        f"{SOURCE}/import-files",
        "KnowledgeFSSourceImportFilesPayload",
        None,
        "KnowledgeFSSourceImportResponse",
        False,
    ),
)

CASES: dict[str, RouteCase] = {}
for _name, _method, _path, _body, _query, _reply, _idempotent in _ROUTES:
    _bodies = bodies(_body) if _body else []
    _first = replies(_reply)[0]
    CASES.update(
        standard_cases(
            _name,
            RouteCase(
                _method,
                _path,
                body=_bodies[0] if _bodies else None,
                query=_query,
                headers=IDEMPOTENCY if _idempotent else (),
                replies=(_first, _first, _first),
            ),
            replies=replies(_reply),
            bodies=_bodies[1:],
        )
    )

_FILES = f"{SOURCE}/files"
for _label, _files_query in (
    ("full", {"bucket": "b", "continuationToken": "t", "maxKeys": "10", "prefix": "p/"}),
    ("snake", {"continuation_token": "t", "max_keys": "5"}),
    ("bad_keys", {"maxKeys": "0"}),
    ("unknown", {"cursor": "c-1"}),
):
    CASES[f"source_files/{_label}"] = RouteCase(
        "GET", _FILES, query=_files_query, replies=(replies("KnowledgeFSSourceFilesResponse")[0],)
    )
CASES.update(
    standard_cases(
        "source_files",
        RouteCase("GET", _FILES, replies=(replies("KnowledgeFSSourceFilesResponse")[0],)),
        replies=replies("KnowledgeFSSourceFilesResponse"),
    )
)

# Retry reads the run, retries it, then reconciles the import the run belongs to.
_RUN: dict[str, JsonValue] = {**sc.WORKFLOW, "id": "run-1"}
_RETRY_SCENARIOS: dict[str, tuple[JsonValue, ...]] = {
    "queued": (_RUN, _RUN, sc.SOURCE_REPLY, sc.POLICY, sc.SOURCE_REPLY),
    "failed": ({**sc.WORKFLOW_FAILED, "id": "run-1"}, _RUN, sc.SOURCE_REPLY, sc.POLICY),
    "completed": ({**_RUN, "state": "completed"}, sc.SOURCE_REPLY, sc.POLICY, sc.SOURCE_REPLY),
    "snake": (sc.WORKFLOW_SNAKE, sc.WORKFLOW_SNAKE, sc.SOURCE_SNAKE, sc.POLICY_SNAKE),
}
for _label, _replies in _RETRY_SCENARIOS.items():
    _retry = RouteCase("POST", f"{RUN}/retry", replies=_replies)
    CASES[f"workflow_retry/{_label}"] = _retry
    for _error_label, _error in REMOTE_ERRORS.items():
        for _at in range(len(_replies)):
            CASES[f"workflow_retry/{_label}/remote{_at}/{_error_label}"] = RouteCase(
                "POST", f"{RUN}/retry", replies=_replies, remote_error=_error, remote_error_at=_at
            )
CASES.update(standard_cases("workflow_retry", RouteCase("POST", f"{RUN}/retry", replies=_RETRY_SCENARIOS["queued"])))


def _pin_source(value: JsonValue) -> JsonValue:
    if isinstance(value, dict):
        return {
            key: ("src-1" if key in ("sourceId", "source_id") else _pin_source(item)) for key, item in value.items()
        }
    if isinstance(value, list):
        return [_pin_source(item) for item in value]
    return value


# Asynchronous import: every import kind, against a run that belongs to the Source.
for _index, _body in enumerate(bodies("KnowledgeFSAsyncSourceImportPayload")):
    _preview = _body.get("previewWorkflowId", "run-1") if isinstance(_body, dict) else "run-1"
    _run: dict[str, JsonValue] = {**_RUN, "id": _preview, "sourceId": "src-1"}
    _scenarios: dict[str, tuple[JsonValue, ...]] = {
        "plain": (_run, _run, sc.SOURCE_REPLY, sc.SOURCE_REPLY, sc.POLICY, _run, sc.SOURCE_REPLY),
        "snake": (_pin_source(sc.WORKFLOW_SNAKE), _run, sc.SOURCE_SNAKE, sc.SOURCE_SNAKE, sc.POLICY_SNAKE, _run),
    }
    for _label, _replies in _scenarios.items():
        _path = f"{SOURCE}/async-import"
        CASES[f"async_import/k{_index}/{_label}"] = RouteCase(
            "POST", _path, _body, headers=IDEMPOTENCY, replies=_replies
        )
        for _error_label, _error in REMOTE_ERRORS.items():
            for _at in (0, len(_replies) - 1):
                CASES[f"async_import/k{_index}/{_label}/remote{_at}/{_error_label}"] = RouteCase(
                    "POST",
                    _path,
                    _body,
                    headers=IDEMPOTENCY,
                    replies=_replies,
                    remote_error=_error,
                    remote_error_at=_at,
                )
_ASYNC = bodies("KnowledgeFSAsyncSourceImportPayload")[0]
CASES.update(standard_cases("async_import", RouteCase("POST", f"{SOURCE}/async-import", _ASYNC, headers=IDEMPOTENCY)))
