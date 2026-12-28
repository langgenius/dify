"""Requests the Source preview routes are checked with: datasource previews and website preview jobs."""

from __future__ import annotations

from dataclasses import replace

from pydantic import JsonValue

from services.knowledge_fs import product_dto
from tests.helpers.unit.knowledge_fs_console_engines import Answer
from tests.helpers.unit.knowledge_fs_console_routes import RouteCase, standard_cases
from tests.unit_tests.controllers.console.knowledge_fs.route_samples import (
    COMMON_FAILURES,
    bodies,
    model_answer,
    replies,
    reply_mutations,
)

RESOURCES: tuple[tuple[str, str], ...] = (
    ("KnowledgeFSInitialSourcePreviewApi", "/knowledge-fs/source-provider-preview"),
    ("KnowledgeFSInitialSourcePreviewJobsApi", "/knowledge-fs/source-provider-preview/jobs"),
    ("KnowledgeFSInitialSourcePreviewJobApi", "/knowledge-fs/source-provider-preview/jobs/<string:job_id>"),
)

PREVIEW = "/console/api/knowledge-fs/source-provider-preview"
JOBS = f"{PREVIEW}/jobs"
JOB = f"{JOBS}/job-1"

# The datasource preview can refuse the credential, return an answer that does not fit, or fail.
_PREVIEW_FAILURES: dict[str, Answer] = {
    "permission": COMMON_FAILURES["permission"],
    "validation": COMMON_FAILURES["validation"],
    "plugin": lambda: RuntimeError("plugin failed"),
}

CASES: dict[str, RouteCase] = {}

_PREVIEW_SAMPLES = replies("KnowledgeFSInitialSourcePreviewResponse")
_PREVIEW_CASE = RouteCase(
    "POST",
    PREVIEW,
    bodies("KnowledgeFSInitialSourcePreviewPayload")[0],
    engine={"previews.preview": model_answer(product_dto.KnowledgeFSInitialSourcePreviewResponse, _PREVIEW_SAMPLES[0])},
)
CASES.update(
    standard_cases(
        "preview",
        _PREVIEW_CASE,
        bodies=bodies("KnowledgeFSInitialSourcePreviewPayload")[1:],
        engine_failures={
            "previews.preview": _PREVIEW_FAILURES,
            "previews.require_visible_credential": _PREVIEW_FAILURES,
        },
    )
)
for _index, _sample in enumerate(_PREVIEW_SAMPLES):
    CASES[f"preview/reply{_index}"] = replace(
        _PREVIEW_CASE,
        engine={"previews.preview": model_answer(product_dto.KnowledgeFSInitialSourcePreviewResponse, _sample)},
    )

_JOB_SAMPLES = replies("KnowledgeFSNamespacePreviewJobResponse")
_WEBSITE = bodies("KnowledgeFSInitialWebsiteSourcePreviewPayload")
_JOB_BODY: JsonValue = (
    {**_WEBSITE[0], "parameters": {"url": "https://example.com", "depth": 2}} if isinstance(_WEBSITE[0], dict) else None
)
_CREATE = RouteCase("POST", JOBS, _JOB_BODY, replies=(_JOB_SAMPLES[0],))
CASES.update(
    standard_cases(
        "job_create",
        _CREATE,
        replies=_JOB_SAMPLES,
        bodies=_WEBSITE,
        engine_failures={"previews.require_visible_credential": _PREVIEW_FAILURES},
        reply_count=1,
    )
)
_URL_PARAMETERS: dict[str, JsonValue] = {
    "url": {"url": "https://example.com"},
    "blank_url": {"url": "  "},
    "number_url": {"url": 3},
    "no_url": {},
}
for _index, _body in enumerate(_WEBSITE):
    if not isinstance(_body, dict):
        continue
    for _label, _parameters in _URL_PARAMETERS.items():
        CASES[f"job_create/b{_index}/{_label}"] = replace(_CREATE, body={**_body, "parameters": _parameters})
for _label, _reply in reply_mutations(_JOB_SAMPLES[0]).items():
    CASES[f"job_create/damaged/{_label}"] = replace(_CREATE, replies=(_reply,))

for _name, _method in (("job_get", "GET"), ("job_delete", "DELETE")):
    _job = RouteCase(_method, JOB, replies=(_JOB_SAMPLES[0],))
    CASES.update(standard_cases(_name, _job, replies=_JOB_SAMPLES, reply_count=1))
    for _label, _reply in reply_mutations(_JOB_SAMPLES[0]).items():
        CASES[f"{_name}/damaged/{_label}"] = replace(_job, replies=(_reply,))
