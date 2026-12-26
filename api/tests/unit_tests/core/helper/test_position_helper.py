from pathlib import Path
from textwrap import dedent

import pytest

from core.helper.position_helper import get_position_map, is_filtered, pin_position_map, sort_by_position_map


@pytest.fixture
def prepare_example_positions_yaml(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.chdir(tmp_path)
    tmp_path.joinpath("example_positions.yaml").write_text(
        dedent(
            """\
        - first
        - second
        # - commented
        - third

        - 9999999999999
        - forth
        """
        )
    )
    return str(tmp_path)


@pytest.fixture
def prepare_empty_commented_positions_yaml(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.chdir(tmp_path)
    tmp_path.joinpath("example_positions_all_commented.yaml").write_text(
        dedent(
            """\
        # - commented1
        # - commented2
        -
        -

        """
        )
    )
    return str(tmp_path)


def test_position_helper(prepare_example_positions_yaml: str) -> None:
    position_map = get_position_map(folder_path=prepare_example_positions_yaml, file_name="example_positions.yaml")
    assert len(position_map) == 4
    assert position_map == {
        "first": 0,
        "second": 1,
        "third": 2,
        "forth": 3,
    }


def test_position_helper_with_all_commented(prepare_empty_commented_positions_yaml: str) -> None:
    position_map = get_position_map(
        folder_path=prepare_empty_commented_positions_yaml, file_name="example_positions_all_commented.yaml"
    )
    assert position_map == {}


@pytest.mark.parametrize(
    ("include_set", "exclude_set", "expected"),
    [
        (set[str](), {"9999999999999"}, ["forth", "first", "second", "third", "extra1", "extra2"]),
        ({"forth", "first"}, set[str](), ["forth", "first"]),
    ],
    ids=["exclude", "include"],
)
def test_filtered_data_is_sorted_by_pinned_positions(
    prepare_example_positions_yaml: str, include_set: set[str], exclude_set: set[str], expected: list[str]
) -> None:
    position_map = get_position_map(folder_path=prepare_example_positions_yaml, file_name="example_positions.yaml")
    position_map = pin_position_map(original_position_map=position_map, pin_list=["forth", "first"])
    data = ["extra1", "third", "forth", "9999999999999", "second", "first", "extra2"]

    data = [item for item in data if not is_filtered(include_set, exclude_set, item, lambda x: x)]
    sorted_data = sort_by_position_map(position_map=position_map, data=data, name_func=lambda x: x)

    assert sorted_data == expected
