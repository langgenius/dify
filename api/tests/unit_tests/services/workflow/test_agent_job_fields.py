from collections.abc import Mapping

import pytest

from services.workflow.agent_job_fields import with_equal_job_fields

_ROUTES: Mapping[str, object] = {"enabled": True, "routes": [{"id": "yes", "name": "Yes"}, {"id": "no", "name": "No"}]}
_OFF: Mapping[str, object] = {"enabled": False, "routes": []}
_SCORE: Mapping[str, object] = {"name": "score", "type": "number"}


def _step(
    task: str = "Sum up",
    *,
    outputs: tuple[Mapping[str, object], ...] = (),
    routes: Mapping[str, object] = _OFF,
    session: bool = True,
    refs: tuple[Mapping[str, object], ...] = (),
) -> dict[str, object]:
    """A step as an export writes it, with each setting twice."""
    return {
        "type": "agent",
        "agent_task": task,
        "agent_declared_outputs": list(outputs),
        "agent_output_routes": routes,
        "continue_agent_session": session,
        "agent_job": {
            "workflow_prompt": task,
            "declared_outputs": list(outputs),
            "output_routes": routes,
            "continue_agent_session": session,
            "previous_node_output_refs": list(refs),
        },
    }


@pytest.mark.parametrize(
    ("edit", "result"),
    [
        ({"agent_task": "Translate"}, _step("Translate")),
        ({"agent_declared_outputs": [_SCORE]}, _step(outputs=(_SCORE,))),
        ({"agent_output_routes": _ROUTES}, _step(routes=_ROUTES)),
        ({"continue_agent_session": False}, _step(session=False)),
    ],
)
def test_a_setting_edited_on_the_step_reaches_its_job(edit: dict[str, object], result: dict[str, object]) -> None:
    shown = _step()
    without_job = {key: value for key, value in shown.items() if key != "agent_job"}

    assert with_equal_job_fields({**shown, **edit}, shown) == result
    assert with_equal_job_fields({**without_job, **edit}, shown) == result


@pytest.mark.parametrize(
    "result", [_step("Translate"), _step(outputs=(_SCORE,)), _step(routes=_ROUTES), _step(session=False)]
)
def test_a_setting_edited_only_in_the_job_reaches_the_step(result: dict[str, object]) -> None:
    shown = _step()

    assert with_equal_job_fields({**shown, "agent_job": result["agent_job"]}, shown) == result


def test_a_new_step_that_writes_only_its_job_gets_the_same_settings_on_the_step() -> None:
    result = _step("Classify", outputs=(_SCORE,), routes=_ROUTES, session=False)

    assert with_equal_job_fields({"type": "agent", "agent_job": result["agent_job"]}, {}) == result


def test_the_outputs_a_step_reads_follow_its_task_and_stay_when_it_has_none() -> None:
    search = {"selector": ["search", "text"], "node_id": "search", "output": "text"}
    without_task = _step("", refs=(search,))

    assert with_equal_job_fields(without_task, without_task) == without_task
    edited = {**without_task, "agent_task": "Sum up {{#search.text#}}"}
    assert with_equal_job_fields(edited, without_task) == _step("Sum up {{#search.text#}}", refs=(search,))


def test_other_steps_and_steps_without_a_job_come_back_as_sent() -> None:
    tool = {"type": "tool", "agent_job": {"workflow_prompt": "x"}}
    agent = {"type": "agent", "agent_task": "Sum up"}

    assert with_equal_job_fields(tool, {}) == tool
    assert with_equal_job_fields(agent, {}) == agent
