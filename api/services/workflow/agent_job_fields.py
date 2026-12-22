"""The settings an Agent step writes twice in an app folder: on the step, as the canvas has them, and in its job.

The app stores both and runs the job. An editor may change either copy, so the two are made equal before anything
reads them.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from core.agent.workflow_references import (
    extract_workflow_node_output_selectors,
    workflow_previous_node_output_refs_from_selectors,
)
from graphon.enums import BuiltinNodeTypes
from services.agent.dsl_entities import AGENT_NODE_JOB_DSL_KEY

_PROMPT_KEY: Final = "workflow_prompt"
_REFS_KEY: Final = "previous_node_output_refs"
# Step setting to job setting.
_TWINS: Final[Mapping[str, str]] = {
    "agent_task": _PROMPT_KEY,
    "agent_declared_outputs": "declared_outputs",
    "agent_output_routes": "output_routes",
    "continue_agent_session": "continue_agent_session",
}


def with_equal_job_fields(data: Mapping[str, Any], shown: Mapping[str, Any]) -> dict[str, Any]:
    """An Agent step's ``data`` with each setting it writes twice given one value; other steps come back as sent.

    ``shown`` is the step as its editor got it, empty for a new step. The step's own setting wins, unless only the job
    was edited. A job left out is the shown one. Values are not checked here.
    """
    shown_job = _job(shown)
    job = _job(data) if AGENT_NODE_JOB_DSL_KEY in data else shown_job
    if data.get("type", shown.get("type")) != BuiltinNodeTypes.AGENT or not job:
        return dict(data)
    step, merged = dict(data), dict(job)
    for step_key, job_key in _TWINS.items():
        only_job_edited = data.get(step_key) == shown.get(step_key) and job.get(job_key) != shown_job.get(job_key)
        if step_key in data and not (only_job_edited and job_key in job):
            merged[job_key] = data[step_key]
        elif job_key in job:
            step[step_key] = job[job_key]
    prompt = merged.get(_PROMPT_KEY)
    if isinstance(prompt, str) and prompt and prompt != shown_job.get(_PROMPT_KEY):
        # As on the canvas, a task names the outputs it reads; without a task the job's own list counts.
        refs = workflow_previous_node_output_refs_from_selectors(extract_workflow_node_output_selectors(prompt))
        merged[_REFS_KEY] = [ref.model_dump(mode="json", exclude_none=True) for ref in refs]
    return {**step, AGENT_NODE_JOB_DSL_KEY: merged}


def _job(data: Mapping[str, Any]) -> Mapping[str, Any]:
    job = data.get(AGENT_NODE_JOB_DSL_KEY)
    return job if isinstance(job, Mapping) else {}
