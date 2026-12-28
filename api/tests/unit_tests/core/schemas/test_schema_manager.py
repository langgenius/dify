from pathlib import Path

from core.schemas.registry import SchemaRegistry
from core.schemas.schema_manager import SchemaManager


def test_init_with_provided_registry(tmp_path: Path) -> None:
    registry = SchemaRegistry(str(tmp_path))
    manager = SchemaManager(registry=registry)
    assert manager.registry is registry


def test_init_with_default_registry() -> None:
    assert SchemaManager().registry is SchemaRegistry.default_registry()


def test_get_all_schema_definitions(tmp_path: Path) -> None:
    registry = SchemaRegistry(str(tmp_path))
    registry.versions = {"v1": {"other": {}}, "v2": {"schema1": {}, "schema2": {}}}
    manager = SchemaManager(registry=registry)

    assert manager.get_all_schema_definitions(version="v2") == [
        {"name": "schema1", "label": "schema1", "schema": dict[str, object]()},
        {"name": "schema2", "label": "schema2", "schema": dict[str, object]()},
    ]
    assert manager.get_all_schema_definitions() == [
        {"name": "other", "label": "other", "schema": dict[str, object]()},
    ]


def test_get_schema_by_name(tmp_path: Path) -> None:
    registry = SchemaRegistry(str(tmp_path))
    manager = SchemaManager(registry=registry)
    assert manager.get_schema_by_name("my_schema", version="v1") is None

    registry.versions = {"v1": {"my_schema": {"type": "object"}}, "v2": {"my_schema": {"type": "string"}}}

    assert manager.get_schema_by_name("my_schema", version="v1") == {"name": "my_schema", "schema": {"type": "object"}}
    assert manager.get_schema_by_name("my_schema", version="v2") == {"name": "my_schema", "schema": {"type": "string"}}
    assert manager.get_schema_by_name("my_schema") == {"name": "my_schema", "schema": {"type": "object"}}
    assert manager.get_schema_by_name("non_existent", version="v1") is None


def test_list_available_schemas_and_versions(tmp_path: Path) -> None:
    registry = SchemaRegistry(str(tmp_path))
    registry.versions = {"v2": {"other": {}}, "v1": {"schema2": {}, "schema1": {}}}
    manager = SchemaManager(registry=registry)

    assert manager.list_available_schemas(version="v1") == ["schema1", "schema2"]
    assert manager.list_available_schemas(version="v2") == ["other"]
    assert manager.list_available_schemas() == ["schema1", "schema2"]
    assert manager.list_available_versions() == ["v1", "v2"]
