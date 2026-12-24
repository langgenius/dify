"""The archive of Dify's own skill, as an agent downloads it."""

from __future__ import annotations

import io
import tarfile
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from flask import Flask

from controllers.openapi import agent_skill

_URL = "/openapi/v1/mcp/difyctl.tar.gz"
_SKILL_DIR = Path(__file__).resolve().parents[5] / "skills" / "difyctl"


@pytest.fixture
def skill_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """The folder the server reads instead of its own; it does not exist yet."""
    monkeypatch.setattr(agent_skill, "_SKILL_DIR", tmp_path / "difyctl")
    agent_skill.skill_archive.cache_clear()
    yield tmp_path / "difyctl"
    agent_skill.skill_archive.cache_clear()


def _downloaded(app: Flask) -> tarfile.TarFile:
    response = app.test_client().get(_URL)
    assert response.status_code == 200
    return tarfile.open(fileobj=io.BytesIO(response.get_data()))


def _files(folder: Path) -> dict[Path, bytes]:
    files = (path for path in folder.rglob("*") if path.is_file() and not path.name.startswith("."))
    return {path.relative_to(folder): path.read_bytes() for path in files}


def test_anyone_can_download_the_whole_skill(openapi_app: Flask, tmp_path: Path) -> None:
    _downloaded(openapi_app).extractall(tmp_path, filter="data")

    assert [path.name for path in tmp_path.iterdir()] == ["difyctl"]
    assert _files(tmp_path / "difyctl") == _files(_SKILL_DIR)


def test_scripts_are_executable_and_hidden_files_and_links_stay_out(openapi_app: Flask, skill_dir: Path) -> None:
    (skill_dir / ".cache").mkdir(parents=True)
    for name, text in (("SKILL.md", "hi"), ("run.sh", "#!/bin/sh\n"), (".DS_Store", "x"), (".cache/a.md", "x")):
        (skill_dir / name).write_text(text)
    (skill_dir.parent / "secret").write_text("x")
    (skill_dir / "link.md").symlink_to(skill_dir.parent / "secret")

    modes = {member.name: member.mode for member in _downloaded(openapi_app).getmembers()}

    assert modes == {"difyctl/SKILL.md": 0o644, "difyctl/run.sh": 0o755}


def test_a_folder_without_its_first_page_is_not_offered(openapi_app: Flask, skill_dir: Path) -> None:
    (skill_dir / "references").mkdir(parents=True)

    assert openapi_app.test_client().get(_URL).status_code == 404


def test_it_is_gone_when_mcp_is_off(openapi_app: Flask, config_overrides: Callable[..., None]) -> None:
    config_overrides(OPENAPI_MCP_ENABLED=False)

    assert openapi_app.test_client().get(_URL).status_code == 404
