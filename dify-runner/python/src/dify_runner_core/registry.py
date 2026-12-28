"""Graphon registry utilities. The host supplies the production package list."""

import importlib
import pkgutil
from collections.abc import Callable, Iterator, Mapping, MutableMapping
from typing import override

from graphon.enums import NodeType
from graphon.nodes.base.node import Node

type Versions = Mapping[str, type[Node]]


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
