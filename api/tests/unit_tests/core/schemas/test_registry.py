import json
import logging
from pathlib import Path

import pytest

from core.schemas.registry import SchemaRegistry


class TestSchemaRegistry:
    def test_initialization(self, tmp_path: Path) -> None:
        base_dir = tmp_path / "schemas"
        base_dir.mkdir()
        registry = SchemaRegistry(str(base_dir))
        assert registry.base_dir == base_dir
        assert registry.versions == {}
        assert registry.metadata == {}

    def test_default_registry_singleton(self) -> None:
        registry1 = SchemaRegistry.default_registry()
        registry2 = SchemaRegistry.default_registry()
        assert registry1 is registry2
        assert isinstance(registry1, SchemaRegistry)

    def test_load_all_versions_non_existent_dir(self, tmp_path: Path) -> None:
        base_dir = tmp_path / "non_existent"
        registry = SchemaRegistry(str(base_dir))
        registry.load_all_versions()
        assert registry.versions == {}

    def test_load_all_versions_loads_only_json_files_in_version_dirs(self, tmp_path: Path) -> None:
        documented_schema = {"title": "Test Schema", "description": "A test schema", "deprecated": True}
        (tmp_path / "v1").mkdir()
        (tmp_path / "v1" / "test.json").write_text(json.dumps(documented_schema))
        (tmp_path / "v1" / "bare.json").write_text("{}")
        (tmp_path / "v1" / "not_a_schema.txt").write_text("content")
        (tmp_path / "v2").mkdir()
        (tmp_path / "not_a_version_dir").mkdir()
        (tmp_path / "not_a_version_dir" / "ignored.json").write_text("{}")
        (tmp_path / "some_file.txt").write_text("content")
        (tmp_path / "v3").write_text("a file, not a version directory")

        registry = SchemaRegistry(str(tmp_path))
        registry.load_all_versions()

        assert registry.versions == {"v1": {"test": documented_schema, "bare": {}}, "v2": {}}
        assert registry.metadata == {
            "https://dify.ai/schemas/v1/test.json": {
                "version": "v1",
                "title": "Test Schema",
                "description": "A test schema",
                "deprecated": True,
            },
            "https://dify.ai/schemas/v1/bare.json": {
                "version": "v1",
                "title": "",
                "description": "",
                "deprecated": False,
            },
        }

    def test_load_version_dir_non_existent(self, tmp_path: Path) -> None:
        version_dir = tmp_path / "non_existent"
        registry = SchemaRegistry(str(tmp_path))
        registry._load_version_dir("v1", version_dir)
        assert "v1" not in registry.versions

    def test_unreadable_schemas_are_logged_and_skipped(self, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
        version_dir = tmp_path / "v1"
        version_dir.mkdir()
        (version_dir / "invalid.json").write_text("invalid json")
        # Opening a directory raises a real OSError.
        (version_dir / "error.json").mkdir()
        (version_dir / "valid.json").write_text('{"type": "object"}')

        registry = SchemaRegistry(str(tmp_path))
        with caplog.at_level(logging.WARNING, logger="core.schemas.registry"):
            registry.load_all_versions()

        assert registry.versions == {"v1": {"valid": {"type": "object"}}}
        assert list(registry.metadata) == ["https://dify.ai/schemas/v1/valid.json"]
        assert sorted(caplog.record_tuples) == [
            (
                "core.schemas.registry",
                logging.WARNING,
                f"Failed to load schema v1/error: [Errno 21] Is a directory: '{version_dir / 'error.json'}'",
            ),
            (
                "core.schemas.registry",
                logging.WARNING,
                "Failed to load schema v1/invalid: Expecting value: line 1 column 1 (char 0)",
            ),
        ]

    def test_get_schema(self) -> None:
        registry = SchemaRegistry("/tmp")
        registry.versions = {"v1": {"test": {"type": "object"}}}

        # Valid URI
        assert registry.get_schema("https://dify.ai/schemas/v1/test.json") == {"type": "object"}

        # Invalid URI
        assert registry.get_schema("invalid-uri") is None

        # Missing version
        assert registry.get_schema("https://dify.ai/schemas/v2/test.json") is None

    def test_list_versions(self) -> None:
        registry = SchemaRegistry("/tmp")
        registry.versions = {"v2": {}, "v1": {}}
        assert registry.list_versions() == ["v1", "v2"]

    def test_list_schemas(self) -> None:
        registry = SchemaRegistry("/tmp")
        registry.versions = {"v1": {"b": {}, "a": {}}}

        assert registry.list_schemas("v1") == ["a", "b"]
        assert registry.list_schemas("v2") == []

    def test_get_all_schemas_for_version(self) -> None:
        registry = SchemaRegistry("/tmp")
        registry.versions = {"v1": {"test": {"title": "Test Label"}}}
        titled: dict[str, object] = {"name": "test", "label": "Test Label", "schema": {"title": "Test Label"}}

        assert registry.get_all_schemas_for_version("v1") == [titled]

        # The name is the label if the title is missing
        registry.versions["v1"]["no_title"] = dict[str, object]()
        assert registry.get_all_schemas_for_version("v1") == [
            titled,
            {"name": "no_title", "label": "no_title", "schema": dict[str, object]()},
        ]

        # Empty if version missing
        assert registry.get_all_schemas_for_version("v2") == []
