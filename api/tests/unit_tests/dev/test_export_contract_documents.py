"""Tests for the document export that the frontend contracts are rendered from."""

import json
import os
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

from dev import cached_console_openapi, export_contract_documents
from dev.cached_console_openapi import cached_code
from dev.export_contract_documents import export_documents, main


@pytest.fixture(autouse=True)
def _keep_import_machinery(monkeypatch: pytest.MonkeyPatch) -> None:
    # The script replaces how its own process loads modules; the test process must not change.
    monkeypatch.setattr(cached_console_openapi, "source_imports", lambda **_: [])


def test_exports_every_surface() -> None:
    documents = export_documents()

    assert {
        "console-openapi.json",
        "fastopenapi-console-openapi.json",
        "openapi-openapi.json",
        "service-openapi.json",
        "web-openapi.json",
    } <= documents.keys()
    assert all(document["paths"] for document in documents.values())

    operations = [
        operation
        for item in documents["fastopenapi-console-openapi.json"]["paths"].values()
        for operation in item.values()
        if isinstance(operation, dict)
    ]
    assert operations
    assert all(operation["x-source-location"]["file"].endswith(".py") for operation in operations)


def test_writes_only_the_documents_to_stdout(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[str] = []

    def export() -> dict[str, bool]:
        calls.append("export")
        sys.stdout.write("backend log\n")
        return {"documents": True}

    # The script clears its own environment; the test process must keep it.
    monkeypatch.setattr(cached_console_openapi, "ignore_local_settings", lambda: calls.append("ignore settings"))
    monkeypatch.setattr(export_contract_documents, "export_documents", export)

    main()

    # Models read settings on import, so they must be gone before the export starts.
    assert calls == ["ignore settings", "export"]
    output = capsys.readouterr()
    assert json.loads(output.out) == {"documents": True}
    assert "backend log" in output.err


def test_lists_repository_sources_without_dependencies(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # A module can be read without staying in `sys.modules`.
    removed = str(export_contract_documents.API_ROOT / "tasks/removed.py")
    monkeypatch.setattr(cached_console_openapi, "source_imports", lambda **_: [removed])
    monkeypatch.setattr(cached_console_openapi, "ignore_local_settings", lambda: None)
    monkeypatch.setattr(export_contract_documents, "export_documents", lambda: {"documents": True})

    main(["--with-sources"])

    output = json.loads(capsys.readouterr().out)
    assert output["documents"] == {"documents": True}
    assert {"api/dev/cached_console_openapi.py", "api/tasks/removed.py"} <= set(output["sources"])
    assert not any(".venv" in source or source.startswith("/") for source in output["sources"])


def test_bytecode_cache_follows_content_instead_of_timestamps(tmp_path: Path) -> None:
    module = tmp_path / "model.py"

    def value() -> object:
        loader = SourceFileLoader("model", str(module))
        namespace: dict[str, object] = {}
        exec(cached_code(loader, module.read_bytes()), namespace)  # noqa: S102 -- compiled from the fixture above
        return namespace["VALUE"]

    module.write_text("VALUE = 1\n")
    stat = module.stat()
    assert value() == 1
    [cache] = (tmp_path / "__pycache__").iterdir()
    written = cache.read_bytes()
    assert value() == 1
    assert cache.read_bytes() == written

    module.write_text("VALUE = 2\n")
    os.utime(module, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert value() == 2

    # A damaged cache is replaced.
    cache.write_bytes(cache.read_bytes()[:-4])
    assert value() == 2
