import re
from pathlib import Path

import pytest

from libs.file_utils import normalize_basename, search_file_upwards


def test_search_file_upwards_found_in_parent(tmp_path: Path) -> None:
    base = tmp_path / "a" / "b" / "c"
    base.mkdir(parents=True)

    target = tmp_path / "a" / "target.txt"
    target.write_text("ok", encoding="utf-8")

    found = search_file_upwards(base, "target.txt", max_search_parent_depth=5)
    assert found == target


def test_search_file_upwards_found_in_current(tmp_path: Path) -> None:
    base = tmp_path / "x"
    base.mkdir()
    target = base / "here.txt"
    target.write_text("x", encoding="utf-8")

    found = search_file_upwards(base, "here.txt", max_search_parent_depth=1)
    assert found == target


def test_search_file_upwards_not_found_raises(tmp_path: Path) -> None:
    base = tmp_path / "m" / "n"
    base.mkdir(parents=True)
    with pytest.raises(
        ValueError,
        match=re.escape(
            f"File 'missing.txt' not found in the directory '{base}' or its parent directories in depth of 3."
        ),
    ) as exc:
        search_file_upwards(base, "missing.txt", max_search_parent_depth=3)
    # error message should contain file name and base path
    msg = str(exc.value)
    assert "missing.txt" in msg
    assert str(base) in msg


def test_search_file_upwards_root_breaks_and_raises() -> None:
    # Using filesystem root triggers the 'break' branch (parent == current)
    with pytest.raises(
        ValueError,
        match=(
            "File '__definitely_not_exists__\\.txt' not found in the directory '/' "
            "or its parent directories in depth of 1\\."
        ),
    ):
        search_file_upwards(Path("/"), "__definitely_not_exists__.txt", max_search_parent_depth=1)


def test_search_file_upwards_depth_limit_raises(tmp_path: Path) -> None:
    base = tmp_path / "a" / "b" / "c"
    base.mkdir(parents=True)
    target = tmp_path / "a" / "target.txt"
    target.write_text("ok", encoding="utf-8")
    # The file is 2 levels up from `c` (in `a`), but search depth is only 2.
    # The search path is `c` (depth 1) -> `b` (depth 2). The file is in `a` (would need depth 3).
    # So, this should not find the file and should raise an error.
    with pytest.raises(
        ValueError,
        match=re.escape(
            f"File 'target.txt' not found in the directory '{base}' or its parent directories in depth of 2."
        ),
    ):
        search_file_upwards(base, "target.txt", max_search_parent_depth=2)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("report.pdf", "report.pdf"),
        ("../nested/dir/report.pdf", "report.pdf"),
        (r"C:\nested\report.pdf", "report.pdf"),
        ("  report.pdf  ", "report.pdf"),
        (None, None),
        ("", None),
        ("   ", None),
        (".", None),
        ("..", None),
        ("dir/..", None),
    ],
)
def test_normalize_basename_extracts_safe_filename_or_none(raw: str | None, expected: str | None) -> None:
    assert normalize_basename(raw) == expected
