"""The settings an Agent step has twice in a package: on the step, as the canvas has them, and in its job.

An app folder shows each of them once, on the step, so an editor can't change one copy and leave the other. A package
needs both again, since the job is what runs.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, Final

from domain.workflow.agent_node import AGENT_NODE_JOB_DSL_KEY, is_dify_agent_node_data

AGENT_OUTPUTS_KEY: Final = "agent_declared_outputs"
_PROMPT_KEY: Final = "workflow_prompt"
_REFS_KEY: Final = "previous_node_output_refs"
# Made by the server for each chat history an Agent step starts, on the step and in its job.
_STEP_GENERATION_KEY: Final = "agent_session_generation"
_JOB_GENERATION_KEY: Final = "session_generation"
# Step setting to job setting.
_TWINS: Final[Mapping[str, str]] = {
    "agent_task": _PROMPT_KEY,
    AGENT_OUTPUTS_KEY: "declared_outputs",
    "agent_output_routes": "output_routes",
    "continue_agent_session": "continue_agent_session",
}


def with_settings_once(data: Mapping[str, Any], shown: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """An Agent step's ``data`` without its job's copies; a setting written only in the job moves to the step.

    ``shown`` is the step the editor started from, already in this form: a job that is sent keeps the settings it
    leaves out from there. A job with nothing left is gone. A step without a job comes back as sent.
    """
    job = data.get(AGENT_NODE_JOB_DSL_KEY)
    if not isinstance(job, Mapping):
        return dict(data)
    moved = {step_key: job[job_key] for step_key, job_key in _TWINS.items() if job_key in job}
    step = {**moved, **data}
    # A task names the outputs it reads; without one the job's own list counts.
    hidden = {*_TWINS.values(), *((_REFS_KEY,) if step.get("agent_task") else ())}
    own = {key: value for key, value in job.items() if key not in hidden}
    shown_job = (shown or {}).get(AGENT_NODE_JOB_DSL_KEY)
    kept = shown_job if isinstance(shown_job, Mapping) else {}
    rest = {**kept, **own}
    if rest:
        return {**step, AGENT_NODE_JOB_DSL_KEY: rest}
    return {key: value for key, value in step.items() if key != AGENT_NODE_JOB_DSL_KEY}


def with_settings_in_job(
    data: Mapping[str, Any], outputs_read: Callable[[str], list[dict[str, Any]]]
) -> dict[str, Any]:
    """An Agent step's ``data``, in the form of ``with_settings_once``, with its job complete; others as they are.

    ``outputs_read`` gives the outputs of other steps a task names, as a job lists them.
    """
    job = data.get(AGENT_NODE_JOB_DSL_KEY, {})
    if not is_dify_agent_node_data(data) or not isinstance(job, Mapping):
        return dict(data)
    settings = {job_key: data[step_key] for step_key, job_key in _TWINS.items() if step_key in data}
    prompt = settings.get(_PROMPT_KEY)
    refs = {_REFS_KEY: outputs_read(prompt)} if isinstance(prompt, str) and prompt else {}
    complete = {**job, **settings, **refs}
    return {**data, AGENT_NODE_JOB_DSL_KEY: complete} if complete else dict(data)


def session_generations(data: Mapping[str, Any]) -> list[str]:
    """The paths of the session generations a step carries."""
    job = data.get(AGENT_NODE_JOB_DSL_KEY)
    on_step = [_STEP_GENERATION_KEY] if _STEP_GENERATION_KEY in data else []
    in_job = isinstance(job, Mapping) and _JOB_GENERATION_KEY in job
    return [*on_step, *([f"{AGENT_NODE_JOB_DSL_KEY}.{_JOB_GENERATION_KEY}"] if in_job else [])]


def without_session_generations(data: Mapping[str, Any]) -> dict[str, Any]:
    step = {key: value for key, value in data.items() if key != _STEP_GENERATION_KEY}
    job = step.get(AGENT_NODE_JOB_DSL_KEY)
    if not isinstance(job, Mapping):
        return step
    return {**step, AGENT_NODE_JOB_DSL_KEY: {key: value for key, value in job.items() if key != _JOB_GENERATION_KEY}}
