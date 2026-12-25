"""Compatibility binding for vector callers without an injected application runtime."""

from typing import TYPE_CHECKING

from flask import current_app

if TYPE_CHECKING:
    from services.knowledge.embedding.vector import VectorRuntime


def current_vector_runtime() -> "VectorRuntime":
    """Resolve only on a backend operation requiring application collaborators."""
    return current_app.extensions["knowledge_vectors"]
