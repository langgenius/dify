import pytest

from domain.app_folder.document import VARIABLE_LISTS, AppFolder, JsonMapping


def _folder(app: JsonMapping) -> AppFolder:
    return AppFolder(app=app, files={})


def test_a_setting_left_out_is_kept_and_an_empty_one_clears() -> None:
    saved = _folder(
        {
            "app": {"mode": "workflow", "name": "Support"},
            "workflow": {"graph": {"nodes": []}, "environment_variables": [{"name": "KEY"}], "features": {"a": 1}},
        }
    )
    sent = _folder({"app": {"name": "Refunds"}, "workflow": {"graph": {"nodes": [1]}, "environment_variables": []}})

    kept = sent.with_kept_settings(saved)

    assert kept.app == {
        "app": {"mode": "workflow", "name": "Refunds"},
        "workflow": {"graph": {"nodes": [1]}, "environment_variables": [], "features": {"a": 1}},
    }
    assert saved.with_kept_settings(saved) == saved


def test_a_variable_is_the_saved_one_of_its_name() -> None:
    saved = {"id": "v1", "name": "city", "selector": ["conversation", "city"], "value_type": "string", "value": "Oslo"}
    listed: dict[str, object] = {"environment_variables": [], "conversation_variables": [saved]}
    sent: list[dict[str, object]] = [
        {"name": "city", "value_type": "string", "description": "Where to"},
        {"name": "budget", "value_type": "number", "value": 0},
    ]

    without_value = {key: value for key, value in saved.items() if key != "value"}

    def kept(variables: object) -> object:
        folder = _folder({"workflow": {"conversation_variables": variables}})
        return folder.with_kept_settings(_folder({"workflow": listed})).app["workflow"]["conversation_variables"]

    assert kept([*sent, "note"]) == [{**saved, "description": "Where to"}, {**sent[1], "value_type": "integer"}, "note"]
    assert kept([{"name": "city", "value_type": "number"}]) == [
        {"id": "v1", "name": "city", "selector": ["conversation", "city"], "value_type": "number"}
    ]
    assert kept("x") == "x"
    assert kept([{"name": "city", "value_type": []}]) == [{**without_value, "value_type": []}]


def test_a_section_of_another_shape_stays_to_be_reported() -> None:
    saved = _folder({"app": {"mode": "workflow"}, "workflow": {"graph": {}}})

    assert _folder({"app": "x", "workflow": None}).with_kept_settings(saved).app == {"app": "x", "workflow": None}


def test_changing_step_data_skips_what_is_no_step_and_leaves_the_folder_alone() -> None:
    nodes = [
        {"id": "a", "data": {"title": "A"}},
        {"id": ["b"], "data": {"title": "B"}},
        {"id": "c", "data": None},
        "note",
    ]
    folder = _folder({"workflow": {"graph": {"nodes": nodes}}})

    changed = folder.with_step_data(lambda step_id, data: {**data, "seen": step_id})

    assert changed.graph["nodes"] == [{"id": "a", "data": {"title": "A", "seen": "a"}}, *nodes[1:]]
    assert dict(folder.steps()) == {"a": {"title": "A"}}


@pytest.mark.parametrize("listed_in", VARIABLE_LISTS)
@pytest.mark.parametrize(
    ("stored", "sent", "same"),
    [
        (("integer", 18), ("number", 18), True),
        (("float", 1.5), ("number", 1.5), True),
        (("integer", 18), ("integer", 18), True),
        (("integer", 18), ("number", 19), False),
        (("integer", 18), ("number", 1.5), False),
        (("integer", 18), ("string", "18"), False),
    ],
)
def test_a_number_is_the_same_whichever_name_its_type_has(
    listed_in: str, stored: tuple[str, object], sent: tuple[str, object], same: bool
) -> None:
    def folder(value_type: str, value: object) -> AppFolder:
        return _folder({"workflow": {listed_in: [{"name": "limit", "value_type": value_type, "value": value}]}})

    saved = folder(*stored)

    assert (folder(*sent).with_kept_settings(saved) == saved) is same
