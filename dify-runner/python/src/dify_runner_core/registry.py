"""Runner-owned node catalog and authoring schema adapters."""

import importlib
import pkgutil
from collections.abc import Callable, Iterator, Mapping, MutableMapping
from functools import lru_cache
from typing import override

from graphon.enums import NodeType
from graphon.nodes.base.node import Node

type Versions = Mapping[str, type[Node]]


@lru_cache(maxsize=1)
def register_nodes() -> None:
    import_node_package("graphon.nodes")
    for name in (
        "trigger_webhook",
        "trigger_schedule",
        "trigger_plugin",
        "agent_loop",
        "intent_executor",
    ):
        import_node_package(f"dify_runner_core.nodes.{name}")


class AuthoringSchema:
    """Expose validation and selector discovery without a Graphon execution class."""

    @classmethod
    def _get_node_data_type(cls):
        return cls.data_model

    @classmethod
    def validate_node_data(cls, data):
        return cls.data_model.model_validate(
            data.model_dump() if hasattr(data, "model_dump") else data
        )

    @classmethod
    def get_default_config(cls, filters=None):
        return {}

    @classmethod
    def extract_variable_selector_to_variable_mapping(cls, *, graph_config, config):
        return cls._extract_variable_selector_to_variable_mapping(
            graph_config=graph_config,
            node_id=config["id"],
            node_data=cls.validate_node_data(config["data"]),
        )

    @classmethod
    def _extract_variable_selector_to_variable_mapping(cls, **kwargs):
        return {}


def authoring_catalog(*schemas):
    """Overlay editor-specific schemas without mutating Graphon's execution registry."""
    register_nodes()
    catalog = dict(Node.get_node_type_classes_mapping())
    for schema in schemas:
        versions = dict(catalog.get(schema.node_type, {}))
        versions[schema.version()] = schema
        versions["latest"] = schema
        catalog[schema.node_type] = versions
    return catalog


def import_node_package(package_name: str) -> None:
    """Import a trusted package tree for its node registrations; propagate startup errors."""
    package = importlib.import_module(package_name)
    for _, name, _ in pkgutil.walk_packages(package.__path__, package.__name__ + "."):
        importlib.import_module(name)


class NodeRegistryView(MutableMapping[NodeType, Versions]):
    """Keep overrides private to this host while tracking Graphon's registry version."""

    def __init__(self, bootstrap: Callable[[], None]) -> None:
        self._bootstrap = bootstrap
        self._version = -1
        self._base: dict[NodeType, Versions] = {}
        self._deleted: set[NodeType] = set()
        self._overrides: dict[NodeType, Versions] = {}

    def _snapshot(self) -> dict[NodeType, Versions]:
        """Refresh after registration and apply the local overlay without changing global classes."""
        if self._version != Node.get_registry_version():
            self._bootstrap()
            version = Node.get_registry_version()
            self._base = dict(Node.get_node_type_classes_mapping())
            self._version = version
        if not self._deleted and not self._overrides:
            return self._base
        return {
            k: v for k, v in self._base.items() if k not in self._deleted
        } | self._overrides

    @override
    def __getitem__(self, key: NodeType) -> Versions:
        return self._snapshot()[key]

    @override
    def __setitem__(self, key: NodeType, value: Versions) -> None:
        self._deleted.discard(key)
        self._overrides[key] = value

    @override
    def __delitem__(self, key: NodeType) -> None:
        if key in self._overrides:
            del self._overrides[key]
        elif key in self._snapshot():
            self._deleted.add(key)
        else:
            raise KeyError(key)

    @override
    def __iter__(self) -> Iterator[NodeType]:
        return iter(self._snapshot())

    @override
    def __len__(self) -> int:
        return len(self._snapshot())
