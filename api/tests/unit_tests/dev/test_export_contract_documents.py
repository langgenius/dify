"""Tests for the document export that the frontend contracts are rendered from."""

import json
import sys

import pytest

from dev import cached_console_openapi, export_contract_documents
from dev.export_contract_documents import export_documents, main


@pytest.fixture(autouse=True)
def _keep_import_machinery(monkeypatch: pytest.MonkeyPatch) -> None:
    # The script disables bytecode caches for its own process; the test process must keep them.
    monkeypatch.setattr(cached_console_openapi, "source_imports", lambda: None)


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
