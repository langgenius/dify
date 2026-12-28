import copy
import datetime
import json
import logging
import time
import timeit
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import pytest

from core.schemas import resolve_dify_schema_refs
from core.schemas.registry import SchemaRegistry
from core.schemas.resolver import (
    MaxDepthExceededError,
    SchemaResolver,
    SchemaType,
    _has_dify_refs,
    _has_dify_refs_hybrid,
    _has_dify_refs_recursive,
    _is_dify_schema_ref,
    _remove_metadata_fields,
    parse_dify_schema_uri,
)

FILE_URI = "https://dify.ai/schemas/v1/file.json"
GENERAL_URI = "https://dify.ai/schemas/v1/general_structure.json"
QA_URI = "https://dify.ai/schemas/v1/qa_structure.json"


@pytest.fixture(autouse=True)
def clear_schema_cache() -> Iterator[None]:
    SchemaResolver.clear_cache()
    yield
    SchemaResolver.clear_cache()


def _builtin_schema(name: str) -> dict[str, object]:
    """Read a builtin v1 schema from disk, without the metadata fields that resolution removes."""
    path = SchemaRegistry.default_registry().base_dir / "v1" / f"{name}.json"
    schema: dict[str, object] = json.loads(path.read_text(encoding="utf-8"))
    return {key: value for key, value in schema.items() if key not in {"$id", "$schema", "version"}}


def _wrap(schema: dict[str, object], layers: int) -> dict[str, object]:
    """Put the schema under `layers` nested objects; each layer adds two levels of depth."""
    for _ in range(layers):
        schema = {"type": "object", "properties": {"nested": schema}}
    return schema


SMALL_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {"name": {"type": "string"}, "age": {"type": "number"}},
}
MEDIUM_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        f"field_{i}": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "value": {"type": "number"},
                "items": {"type": "array", "items": {"type": "string"}},
            },
        }
        for i in range(20)
    },
}
LARGE_SCHEMA = _wrap({"type": "object", "properties": dict[str, object]()}, layers=50)
EXTERNAL_REF_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {"external": {"$ref": "https://example.com/schema.json"}, "data": {"type": "string"}},
}


class _UncopyableInt(int):
    """A JSON-serializable number that makes any deep copy of its schema fail."""

    def __deepcopy__(self, _memo: dict[int, object]) -> int:
        raise AssertionError("the schema was deep copied")


class TestSchemaResolver:
    """Test cases for schema reference resolution"""

    def test_simple_ref_resolution(self) -> None:
        """Test resolving a simple $ref to a complete schema without its metadata fields"""
        schema_with_ref = {"$ref": QA_URI}

        resolved = resolve_dify_schema_refs(schema_with_ref)

        assert isinstance(resolved, dict)
        assert resolved == _builtin_schema("qa_structure")
        assert resolved["type"] == "object"
        assert resolved["title"] == "Q&A Structure"
        assert resolved["properties"]["qa_chunks"]["type"] == "array"
        assert schema_with_ref == {"$ref": QA_URI}

    def test_nested_object_with_dify_and_external_refs(self) -> None:
        """Test that only Dify $refs are resolved within an object, on a copy of the input"""
        nested_schema = {
            "type": "object",
            "properties": {
                "external_data": {"$ref": "https://example.com/external-schema.json"},
                "file_data": {"$ref": FILE_URI},
                "metadata": {"type": "string", "description": "Additional metadata"},
            },
        }
        original = copy.deepcopy(nested_schema)

        resolved = resolve_dify_schema_refs(nested_schema)

        assert isinstance(resolved, dict)
        assert resolved == {
            "type": "object",
            "properties": {
                "external_data": {"$ref": "https://example.com/external-schema.json"},
                "file_data": _builtin_schema("file"),
                "metadata": {"type": "string", "description": "Additional metadata"},
            },
        }
        file_schema = resolved["properties"]["file_data"]
        assert file_schema["type"] == "object"
        assert file_schema["title"] == "File"
        assert "name" in file_schema["properties"]
        assert nested_schema == original

    def test_array_items_ref_resolution(self) -> None:
        """Test resolving $refs in array items"""
        array_schema = {
            "type": "array",
            "items": {"$ref": GENERAL_URI},
            "description": "Array of general structures",
        }

        assert resolve_dify_schema_refs(array_schema) == {
            "type": "array",
            "items": {
                "type": "array",
                "title": "General Structure",
                "description": "Schema for general structure (v1) - array of strings",
                "items": {"type": "string"},
            },
            "description": "Array of general structures",
        }

    def test_mixed_nested_structures(self) -> None:
        """Test resolving refs in complex mixed structures"""

        def build_schema(file: SchemaType, qa: SchemaType, general: SchemaType) -> SchemaType:
            return {
                "type": "object",
                "properties": {
                    "files": {"type": "array", "items": file},
                    "nested": {
                        "type": "object",
                        "properties": {
                            "qa": qa,
                            "data": {
                                "type": "array",
                                "items": {"type": "object", "properties": {"general": general}},
                            },
                        },
                    },
                },
            }

        schema = build_schema({"$ref": FILE_URI}, {"$ref": QA_URI}, {"$ref": GENERAL_URI})
        expected = build_schema(
            file=_builtin_schema("file"),
            qa=_builtin_schema("qa_structure"),
            general=_builtin_schema("general_structure"),
        )

        assert resolve_dify_schema_refs(schema, max_depth=20) == expected

    def test_resolver_with_list_schema(self) -> None:
        """Test one resolver with a list as root schema, then with other schemas"""
        list_schema = [{"$ref": FILE_URI}, {"type": "string"}, {"$ref": QA_URI}, {"$ref": FILE_URI}]
        expected = [
            _builtin_schema("file"),
            {"type": "string"},
            _builtin_schema("qa_structure"),
            _builtin_schema("file"),
        ]
        resolver = SchemaResolver()

        assert resolver.resolve(list_schema) == expected
        assert resolver.resolve(list_schema) == expected
        assert resolver.resolve({"$ref": GENERAL_URI}) == _builtin_schema("general_structure")

    @pytest.mark.parametrize(
        "schema",
        [
            {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Name field"},
                    "items": {"type": "array", "items": {"type": "number"}},
                },
                "required": ["name"],
            },
            {"type": "object", "properties": {"external": {"$ref": "https://example.com/external.json"}}},
            # Deeper than the depth limits, which only apply when there are refs to resolve
            _wrap({"type": "string"}, layers=20),
        ],
        ids=["no-refs", "external-ref", "deeply-nested"],
    )
    def test_schema_without_dify_refs_is_returned_unchanged(self, schema: SchemaType) -> None:
        original = copy.deepcopy(schema)

        assert resolve_dify_schema_refs(schema) is schema
        assert SchemaResolver().resolve(schema) is schema
        assert schema == original

    def test_schema_without_refs_is_not_deep_copied(self) -> None:
        schema = {"type": "object", "maxProperties": _UncopyableInt(3), "properties": {"name": {"type": "string"}}}

        assert resolve_dify_schema_refs(schema) is schema
        assert SchemaResolver().resolve(schema) is schema

    def test_primitive_types_unchanged(self) -> None:
        """Test that primitive types are returned unchanged"""
        assert resolve_dify_schema_refs("string") == "string"
        assert resolve_dify_schema_refs(123) == 123
        assert resolve_dify_schema_refs(True) is True
        assert resolve_dify_schema_refs(None) is None
        assert resolve_dify_schema_refs(float("3.14")) == float("3.14")

    def test_recursion_depth_protection(self) -> None:
        """Test that the exact depth limit is enforced; the wrapped Q&A schema needs a limit of 11"""
        schema = _wrap({"$ref": QA_URI}, layers=2)
        expected = _wrap(_builtin_schema("qa_structure"), layers=2)

        assert resolve_dify_schema_refs(schema, max_depth=25) == expected
        assert resolve_dify_schema_refs(schema, max_depth=11) == expected

        # 10 is reached inside the referenced schema, 5 when the reference is replaced
        for max_depth in (10, 5):
            with pytest.raises(MaxDepthExceededError) as exc_info:
                resolve_dify_schema_refs(schema, max_depth=max_depth)
            assert exc_info.value.max_depth == max_depth
            assert str(exc_info.value) == f"Maximum resolution depth ({max_depth}) exceeded"

    def test_recursion_depth_protection_in_lists(self) -> None:
        schema = [[{"$ref": FILE_URI}]]

        assert resolve_dify_schema_refs(schema, max_depth=6) == [[_builtin_schema("file")]]
        with pytest.raises(MaxDepthExceededError, match=r"^Maximum resolution depth \(1\) exceeded$"):
            resolve_dify_schema_refs(schema, max_depth=1)

    def test_default_recursion_depth(self) -> None:
        # These schemas need limits of 29 and 31
        expected = _wrap(_builtin_schema("qa_structure"), layers=11)
        assert resolve_dify_schema_refs(_wrap({"$ref": QA_URI}, layers=11)) == expected
        with pytest.raises(MaxDepthExceededError, match=r"^Maximum resolution depth \(30\) exceeded$"):
            resolve_dify_schema_refs(_wrap({"$ref": QA_URI}, layers=12))

    def test_circular_reference_detection(self, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
        """Test that a schema that refers to itself is marked and logged"""
        uri = "https://dify.ai/schemas/v1/circular.json"
        registry = SchemaRegistry(str(tmp_path))
        registry.versions = {"v1": {"circular": {"$ref": uri, "type": "object"}}}

        with caplog.at_level(logging.WARNING, logger="core.schemas.resolver"):
            resolved = resolve_dify_schema_refs({"$ref": uri}, registry=registry)

        assert resolved == {"$ref": uri, "type": "object", "$circular_ref": True}
        assert caplog.record_tuples == [
            ("core.schemas.resolver", logging.WARNING, f"Circular reference detected: {uri}")
        ]

    def test_circular_reference_through_another_schema(self, tmp_path: Path) -> None:
        """Test that refs inside referenced schemas are resolved until one closes a circle"""
        parent_uri = "https://dify.ai/schemas/v1/parent.json"
        child_uri = "https://dify.ai/schemas/v1/child.json"
        registry = SchemaRegistry(str(tmp_path))
        registry.versions = {
            "v1": {
                "parent": {"type": "object", "properties": {"child": {"$ref": child_uri}}},
                "child": {"type": "array", "items": {"$ref": parent_uri}},
            }
        }

        assert resolve_dify_schema_refs({"$ref": parent_uri}, registry=registry) == {
            "type": "object",
            "properties": {"child": {"type": "array", "items": {"$ref": parent_uri, "$circular_ref": True}}},
        }

    def test_schema_not_found_handling(self, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
        """Test that the $ref of a missing schema is kept and logged"""
        uri = "https://dify.ai/schemas/v1/unknown.json"

        with caplog.at_level(logging.WARNING, logger="core.schemas.resolver"):
            resolved = resolve_dify_schema_refs({"$ref": uri}, registry=SchemaRegistry(str(tmp_path)))

        assert resolved == {"$ref": uri}
        assert caplog.record_tuples == [("core.schemas.resolver", logging.WARNING, f"Schema not found: {uri}")]

    def test_cache_is_shared_between_resolvers_until_cleared(self, tmp_path: Path) -> None:
        schema = {"$ref": "https://dify.ai/schemas/v1/item.json"}
        registry = SchemaRegistry(str(tmp_path))
        registry.versions = {"v1": {"item": {"type": "string", "title": "Old"}}}
        assert SchemaResolver(registry).resolve(schema) == {"type": "string", "title": "Old"}

        registry.versions = {"v1": {"item": {"type": "integer", "title": "New"}}}
        assert SchemaResolver(registry).resolve(schema) == {"type": "string", "title": "Old"}
        assert resolve_dify_schema_refs(schema, registry=registry) == {"type": "string", "title": "Old"}

        SchemaResolver.clear_cache()
        assert resolve_dify_schema_refs(schema, registry=registry) == {"type": "integer", "title": "New"}

    def test_repeated_references_share_one_registry_lookup(self) -> None:
        """Test that repeated references share cached schema lookups."""
        schema = {"type": "object", "properties": {f"prop_{i}": {"$ref": FILE_URI} for i in range(50)}}
        expected = {"type": "object", "properties": {f"prop_{i}": _builtin_schema("file") for i in range(50)}}
        registry = SchemaRegistry.default_registry()

        with patch.object(registry, "get_schema", wraps=registry.get_schema) as mock_get:
            assert resolve_dify_schema_refs(schema, registry=registry) == expected
            assert resolve_dify_schema_refs(schema, registry=registry) == expected
            # The default registry is the patched one
            assert resolve_dify_schema_refs(schema) == expected

        mock_get.assert_called_once_with("https://dify.ai/schemas/v1/file.json")

    def test_thread_safety(self) -> None:
        """Test that the resolver is thread-safe"""
        schema = {"type": "object", "properties": {f"prop_{i}": {"$ref": FILE_URI} for i in range(10)}}
        expected = {"type": "object", "properties": {f"prop_{i}": _builtin_schema("file") for i in range(10)}}

        with ThreadPoolExecutor(max_workers=10) as executor:
            futures = [executor.submit(resolve_dify_schema_refs, schema) for _ in range(20)]
            results = [future.result() for future in futures]

        assert results == [expected] * 20

    def test_resolver_initialization(self, tmp_path: Path) -> None:
        """Test resolver initialization"""
        # Default initialization
        resolver = SchemaResolver()
        assert resolver.max_depth == 10
        assert resolver.registry is SchemaRegistry.default_registry()

        # Custom initialization
        custom_registry = SchemaRegistry(str(tmp_path))
        resolver = SchemaResolver(registry=custom_registry, max_depth=5)
        assert resolver.max_depth == 5
        assert resolver.registry is custom_registry

    def test_batch_processing_performance(self) -> None:
        """Test that many schemas without refs are returned as they are, in under 1 ms each"""
        # Simulate the plugin tool scenario: many schemas, most without refs
        schemas_without_refs = [
            {
                "type": "object",
                "properties": {f"field_{j}": {"type": "string" if j % 2 else "number"} for j in range(10)},
            }
            for _ in range(100)
        ]

        start = time.perf_counter()
        results = [resolve_dify_schema_refs(schema) for schema in schemas_without_refs]
        batch_time = time.perf_counter() - start

        for original, result in zip(schemas_without_refs, results, strict=True):
            assert result is original
        assert batch_time / len(schemas_without_refs) < 0.001


class TestUtilityFunctions:
    """Test utility functions"""

    def test_is_dify_schema_ref(self) -> None:
        """Test _is_dify_schema_ref function"""
        # Valid Dify refs
        assert _is_dify_schema_ref("https://dify.ai/schemas/v1/file.json")
        assert _is_dify_schema_ref("https://dify.ai/schemas/v2/complex_name.json")
        assert _is_dify_schema_ref("https://dify.ai/schemas/v999/test-file.json")

        # Invalid refs
        assert not _is_dify_schema_ref("https://example.com/schema.json")
        assert not _is_dify_schema_ref("https://dify.ai/other/path.json")
        assert not _is_dify_schema_ref("not a uri")
        assert not _is_dify_schema_ref("")
        assert not _is_dify_schema_ref(None)
        assert not _is_dify_schema_ref(123)
        assert not _is_dify_schema_ref(["list"])

    @pytest.mark.parametrize(
        "schema",
        [
            {"$ref": FILE_URI},
            {"type": "object", "properties": {"data": {"$ref": FILE_URI}}},
            {"type": "object", "properties": {"file": {"$ref": FILE_URI}, "data": {"type": "string"}}},
            [{"type": "string"}, {"$ref": FILE_URI}],
            [{"type": "string"}, {"$ref": QA_URI}],
            {"type": "array", "items": {"type": "object", "properties": {"nested": {"$ref": QA_URI}}}},
            {
                "type": "object",
                "properties": {
                    "level1": {
                        "type": "object",
                        "properties": {"level2": {"type": "array", "items": {"$ref": FILE_URI}}},
                    }
                },
            },
            # A similar URL that is not a reference stands before the reference
            {
                "type": "object",
                "properties": {
                    "config": {
                        "type": "object",
                        "properties": {
                            "dify_url": {"type": "string", "default": "https://dify.ai/schemas/info"},
                            "actual_ref": {"$ref": FILE_URI},
                        },
                    }
                },
            },
            # Not JSON serializable, so hybrid detection falls back to the recursive one
            {"type": "object", "timestamp": datetime.datetime.now(), "data": {"$ref": FILE_URI}},
        ],
    )
    def test_detects_dify_refs(self, schema: SchemaType) -> None:
        assert _has_dify_refs(schema) is True
        assert _has_dify_refs_hybrid(schema) is True
        assert _has_dify_refs_recursive(schema) is True

    @pytest.mark.parametrize(
        "schema",
        [
            {"type": "string"},
            {"type": "object", "properties": {"name": {"type": "string"}}},
            SMALL_SCHEMA,
            [{"type": "string"}, {"type": "number"}],
            [{"type": "string"}, {"type": "number"}, {"type": "object", "properties": {"name": {"type": "string"}}}],
            MEDIUM_SCHEMA,
            LARGE_SCHEMA,
            # References to other places
            {"$ref": "https://example.com/schema.json"},
            {"$ref": "not-a-url"},
            {"type": "object", "properties": {"external": {"$ref": "https://example.com/external.json"}}},
            EXTERNAL_REF_SCHEMA,
            {"$ref": "https://example.com/schema.json", "default": "https://dify.ai/schemas/info"},
            # "$ref" only as text
            {"description": "This mentions $ref but is not a reference"},
            {
                "type": "object",
                "properties": {
                    "description": {
                        "type": "string",
                        "description": "This field explains how $ref works in JSON Schema",
                    }
                },
            },
            # Not JSON serializable
            {"type": "object", "timestamp": datetime.datetime.now()},
            "string",
            123,
            True,
            None,
            list[object](),
        ],
    )
    def test_ignores_schemas_without_dify_refs(self, schema: SchemaType) -> None:
        assert _has_dify_refs(schema) is False
        assert _has_dify_refs_hybrid(schema) is False
        assert _has_dify_refs_recursive(schema) is False

    @pytest.mark.parametrize(
        "schema",
        [SMALL_SCHEMA, MEDIUM_SCHEMA, LARGE_SCHEMA, EXTERNAL_REF_SCHEMA],
        ids=["small", "medium", "large", "external-ref"],
    )
    def test_hybrid_detection_is_not_much_slower_than_recursive(self, schema: SchemaType) -> None:
        hybrid = timeit.timeit(lambda: _has_dify_refs_hybrid(schema), number=10) / 10
        recursive = timeit.timeit(lambda: _has_dify_refs_recursive(schema), number=10) / 10

        # JSON serialization has a fixed cost that dominates small schemas, hence the extra 0.2 ms.
        assert hybrid < recursive * 5 + 2e-4

    def test_has_dify_refs_performance(self) -> None:
        """Test that _has_dify_refs takes less than 10 ms on average for a large schema without refs"""
        large_schema = _wrap({"type": "object", "properties": dict[str, object]()}, layers=100)

        start = time.perf_counter()
        results = [_has_dify_refs(large_schema) for _ in range(50)]
        elapsed = time.perf_counter() - start

        assert not any(results)
        assert elapsed / 50 < 0.01

    def test_parse_dify_schema_uri(self) -> None:
        """Test parse_dify_schema_uri function"""
        # Valid URIs
        assert parse_dify_schema_uri("https://dify.ai/schemas/v1/file.json") == ("v1", "file")
        assert parse_dify_schema_uri("https://dify.ai/schemas/v2/complex_name.json") == ("v2", "complex_name")
        assert parse_dify_schema_uri("https://dify.ai/schemas/v999/test-file.json") == ("v999", "test-file")

        # Invalid URIs
        assert parse_dify_schema_uri("https://example.com/schema.json") == ("", "")
        assert parse_dify_schema_uri("invalid") == ("", "")
        assert parse_dify_schema_uri("") == ("", "")

    def test_remove_metadata_fields(self) -> None:
        """Test that only the metadata fields are removed, on a copy of the schema"""
        schema = {
            "$id": "should be removed",
            "$schema": "should be removed",
            "version": "should be removed",
            "type": "object",
            "title": "should remain",
            "properties": dict[str, object](),
        }
        original = copy.deepcopy(schema)

        assert _remove_metadata_fields(schema) == {
            "type": "object",
            "title": "should remain",
            "properties": dict[str, object](),
        }
        assert schema == original
