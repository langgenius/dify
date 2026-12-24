"""Unit tests for embedding_base.py - the abstract Embeddings base class."""

import asyncio
from typing import override

import pytest

from services.knowledge.embedding.contracts import Embeddings


class _SuperCallingEmbeddings(Embeddings):
    """Overrides each abstract method by delegating to the Embeddings base implementation."""

    @override
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Given the declared arguments, call the base stub and propagate NotImplementedError."""
        return Embeddings.embed_documents(self, texts)

    @override
    def embed_multimodal_documents(self, multimodel_documents: list[dict[str, object]]) -> list[list[float]]:
        """Given the declared arguments, call the base stub and propagate NotImplementedError."""
        return Embeddings.embed_multimodal_documents(self, multimodel_documents)

    @override
    def embed_query(self, text: str) -> list[float]:
        """Given the declared arguments, call the base stub and propagate NotImplementedError."""
        return Embeddings.embed_query(self, text)

    @override
    def embed_multimodal_query(self, multimodel_document: dict[str, object]) -> list[float]:
        """Given the declared arguments, call the base stub and propagate NotImplementedError."""
        return Embeddings.embed_multimodal_query(self, multimodel_document)


def test_sync_methods_are_abstract_and_async_methods_are_optional() -> None:
    assert Embeddings.__abstractmethods__ == {
        "embed_documents",
        "embed_multimodal_documents",
        "embed_query",
        "embed_multimodal_query",
    }


class TestEmbeddingsNotImplemented:
    """Test that abstract methods raise NotImplementedError when called."""

    def test_embed_query_raises_not_implemented(self) -> None:
        """Test that embed_query raises NotImplementedError."""

        partial = _SuperCallingEmbeddings()
        with pytest.raises(NotImplementedError):
            partial.embed_query("test")

    def test_embed_documents_raises_not_implemented(self) -> None:
        """Test that embed_documents raises NotImplementedError."""

        partial = _SuperCallingEmbeddings()
        with pytest.raises(NotImplementedError):
            partial.embed_documents(["test"])

    def test_embed_multimodal_documents_raises_not_implemented(self) -> None:
        """Test that embed_multimodal_documents raises NotImplementedError."""

        partial = _SuperCallingEmbeddings()
        with pytest.raises(NotImplementedError):
            partial.embed_multimodal_documents([{"file_id": "test"}])

    def test_embed_multimodal_query_raises_not_implemented(self) -> None:
        """Test that embed_multimodal_query raises NotImplementedError."""

        partial = _SuperCallingEmbeddings()
        with pytest.raises(NotImplementedError):
            partial.embed_multimodal_query({"file_id": "test"})

    def test_aembed_documents_raises_not_implemented(self) -> None:
        """Test that aembed_documents raises NotImplementedError."""

        partial = _SuperCallingEmbeddings()

        async def run_test() -> None:
            with pytest.raises(NotImplementedError):
                await partial.aembed_documents(["test"])

        asyncio.run(run_test())

    def test_aembed_query_raises_not_implemented(self) -> None:
        """Test that aembed_query raises NotImplementedError."""

        partial = _SuperCallingEmbeddings()

        async def run_test() -> None:
            with pytest.raises(NotImplementedError):
                await partial.aembed_query("test")

        asyncio.run(run_test())
