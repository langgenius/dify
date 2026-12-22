import re
from collections.abc import Mapping

import pytest

from domain.app_folder import agent_job
from domain.app_folder.agent_job import with_settings_once


def _outputs_read(prompt: str) -> list[dict[str, object]]:
    return [
        {"selector": [step_id, output], "node_id": step_id, "output": output}
        for step_id, output in re.findall(r"{{#(\w+)\.(\w+)#}}", prompt)
    ]


def with_settings_in_job(data: Mapping[str, object]) -> dict[str, object]:
    return agent_job.with_settings_in_job(data, _outputs_read)


_ROUTES: Mapping[str, object] = {"enabled": True, "routes": [{"id": "yes", "name": "Yes"}, {"id": "no", "name": "No"}]}
_SCORE: Mapping[str, object] = {"name": "score", "type": "number"}
_SEARCH: Mapping[str, object] = {"selector": ["search", "text"], "node_id": "search", "output": "text"}
_READS = "Sum up {{#search.text#}}"
_AGENT: Mapping[str, object] = {"type": "agent", "version": "2", "agent_node_kind": "dify_agent"}
_SETTINGS: Mapping[str, object] = {
    "agent_task": "Classify",
    "agent_declared_outputs": [_SCORE],
    "agent_output_routes": _ROUTES,
    "continue_agent_session": False,
}
_COPIES: Mapping[str, object] = {
    "workflow_prompt": "Classify",
    "declared_outputs": [_SCORE],
    "output_routes": _ROUTES,
    "continue_agent_session": False,
}
_OWN: Mapping[str, object] = {"human_contacts": [{"id": "ann"}]}
# A step as a package has it, and as a folder shows it.
_PACKAGED: Mapping[str, object] = {
    **_AGENT,
    **_SETTINGS,
    "agent_job": {**_OWN, **_COPIES, "previous_node_output_refs": list[object]()},
}
_SHOWN: Mapping[str, object] = {**_AGENT, **_SETTINGS, "agent_job": _OWN}


def test_a_folder_shows_each_setting_once_and_a_package_gets_it_twice_again() -> None:
    assert with_settings_once(_PACKAGED) == _SHOWN
    assert with_settings_in_job(_SHOWN) == _PACKAGED


@pytest.mark.parametrize("saved_task", ["Classify", "Translate"])
def test_the_step_wins_over_an_old_copy_in_the_job_however_often_it_is_saved(saved_task: str) -> None:
    sent = {**_PACKAGED, "agent_task": "Translate"}

    assert with_settings_once(sent, {**_SHOWN, "agent_task": saved_task}) == {**_SHOWN, "agent_task": "Translate"}


def test_settings_written_only_in_the_job_move_to_the_step() -> None:
    assert with_settings_once({**_AGENT, "agent_job": {**_OWN, **_COPIES}}) == _SHOWN


def test_a_job_that_is_sent_in_part_keeps_the_rest() -> None:
    sent = {**_AGENT, "agent_job": {"workflow_prompt": "Translate"}}

    assert with_settings_once(sent, _SHOWN) == {**_AGENT, "agent_task": "Translate", "agent_job": _OWN}


def test_an_empty_job_hides_no_setting_of_the_step() -> None:
    copies = {**_COPIES, "previous_node_output_refs": list[object]()}

    for job in ({"agent_job": dict[str, object]()}, dict[str, object]()):
        step = with_settings_once({**_AGENT, **_SETTINGS, **job})
        assert with_settings_in_job(step)["agent_job"] == copies


def test_a_task_names_the_outputs_it_reads_and_a_cleared_one_reads_none() -> None:
    packaged = {
        **_AGENT,
        "agent_task": _READS,
        "agent_job": {"workflow_prompt": _READS, "previous_node_output_refs": [_SEARCH]},
    }
    shown = with_settings_once(packaged)

    assert shown == {**_AGENT, "agent_task": _READS}
    assert with_settings_in_job(shown) == packaged
    cleared = with_settings_in_job(with_settings_once({**shown, "agent_task": ""}, shown))
    assert cleared["agent_job"] == {"workflow_prompt": ""}


def test_without_a_task_the_outputs_listed_in_the_job_stay() -> None:
    packaged = {
        **_AGENT,
        "agent_task": "",
        "agent_job": {"workflow_prompt": "", "previous_node_output_refs": [_SEARCH]},
    }

    assert with_settings_in_job(with_settings_once(packaged)) == packaged


def test_other_steps_come_back_as_sent() -> None:
    tool = {"type": "tool", "agent_task": "x"}

    assert with_settings_once(tool) == tool
    assert with_settings_in_job(tool) == tool
