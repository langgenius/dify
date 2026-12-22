import pytest

from services.errors.app import WorkflowHashNotEqualError, WorkflowReplacedError
from services.workflow.draft_replacement import as_tracked, edited_graph, imported_graph, without_replacement_id

_START = {"id": "start", "data": {"type": "start", "title": "Start"}, "position": {"x": 1, "y": 2}}
_GRAPH: dict[str, object] = {"nodes": [_START], "edges": [], "viewport": {"x": 0, "y": 0, "zoom": 1}}
_OTHER: dict[str, object] = {"nodes": [{**_START, "data": {"type": "start", "title": "Begin"}}], "edges": []}


def test_every_import_of_a_new_graph_gets_its_own_id() -> None:
    first = imported_graph(_OTHER, saved=_GRAPH)
    second = imported_graph(_GRAPH, saved=first)

    assert first["replacement_id"] != second["replacement_id"]
    assert without_replacement_id(second) == _GRAPH


def test_an_import_that_changes_nothing_but_the_layout_keeps_the_id() -> None:
    saved = {**_GRAPH, "replacement_id": "import-1"}
    moved: dict[str, object] = {"nodes": [{**_START, "position": {"x": 9, "y": 9}}], "edges": []}

    assert imported_graph(moved, saved=saved)["replacement_id"] == "import-1"
    assert "replacement_id" not in imported_graph(moved, saved=_GRAPH)


def test_an_import_cannot_choose_its_id() -> None:
    sent = {**_OTHER, "replacement_id": "import-1"}

    assert imported_graph(sent, saved={**_GRAPH, "replacement_id": "import-1"})["replacement_id"] != "import-1"


@pytest.mark.parametrize(("sent", "saved"), [("import-1", "import-2"), (None, "import-1"), ("import-1", None)])
def test_an_edit_of_another_imports_graph_is_refused(sent: str | None, saved: str | None) -> None:
    with pytest.raises(WorkflowHashNotEqualError):
        edited_graph({**_OTHER, "replacement_id": sent}, saved={**_GRAPH, "replacement_id": saved})


def test_an_edit_keeps_the_id_also_when_the_caller_does_not_know_it() -> None:
    saved = {**_GRAPH, "replacement_id": "import-1"}

    assert edited_graph(_OTHER, saved=saved) == {**_OTHER, "replacement_id": "import-1"}
    assert edited_graph(_OTHER, saved=_GRAPH) == _OTHER


def test_a_canvas_that_sends_no_id_cannot_save_over_an_import() -> None:
    with pytest.raises(WorkflowReplacedError):
        edited_graph(as_tracked(_OTHER), saved={**_GRAPH, "replacement_id": "import-1"})

    assert edited_graph(as_tracked(_OTHER), saved=_GRAPH) == _OTHER
    assert as_tracked({**_OTHER, "replacement_id": "import-1"})["replacement_id"] == "import-1"
