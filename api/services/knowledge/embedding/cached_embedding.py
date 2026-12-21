import base64
import logging
from typing import Any, cast, override

import numpy as np

from configs import dify_config
from core.entities.embedding_type import EmbeddingInputType
from core.model_manager import ModelInstance
from extensions.ext_redis import redis_client
from graphon.model_runtime.entities.model_entities import ModelPropertyKey
from graphon.model_runtime.model_providers.base.text_embedding_model import TextEmbeddingModel
from libs import helper
from services.knowledge.embedding.contracts import EmbeddingCache, Embeddings

logger = logging.getLogger(__name__)


class CacheEmbedding(Embeddings):
    QUERY_CACHE_TTL = 600

    def __init__(self, model_instance: ModelInstance, *, cache: EmbeddingCache) -> None:
        self._cache = cache
        self._model_instance = model_instance

    @staticmethod
    def _query_cache_key(provider: str, model_name: str, query_hash: str) -> str:
        return f"{provider}_{model_name}_{query_hash}"

    @classmethod
    def get_cached_query_embedding(cls, provider: str, model_name: str, text: str) -> list[float] | None:
        """Return a cached query vector without requiring a model instance."""
        query_hash = helper.generate_text_hash(text)
        embedding_cache_key = cls._query_cache_key(provider, model_name, query_hash)
        embedding = redis_client.get(embedding_cache_key)
        if not embedding:
            return None

        redis_client.expire(embedding_cache_key, cls.QUERY_CACHE_TTL)
        decoded_embedding = np.frombuffer(base64.b64decode(embedding), dtype="float")
        return [float(x) for x in decoded_embedding]

    @override
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embed search docs in batches of 10."""
        keys = [helper.generate_text_hash(text) for text in texts]
        cached = self._cache.load(self._model_instance.provider, self._model_instance.model_name, keys)
        text_embeddings: list[Any] = [cached.get(key) for key in keys]
        embedding_queue_indices = [index for index, key in enumerate(keys) if key not in cached]
        if embedding_queue_indices:
            embedding_queue_texts = [texts[i] for i in embedding_queue_indices]
            try:
                model_type_instance = cast(TextEmbeddingModel, self._model_instance.model_type_instance)
                model_schema = model_type_instance.get_model_schema(
                    self._model_instance.model_name, self._model_instance.credentials
                )
                max_chunks = (
                    model_schema.model_properties[ModelPropertyKey.MAX_CHUNKS]
                    if model_schema and ModelPropertyKey.MAX_CHUNKS in model_schema.model_properties
                    else 1
                )
                for i in range(0, len(embedding_queue_texts), max_chunks):
                    batch_texts = embedding_queue_texts[i : i + max_chunks]

                    embedding_result = self._model_instance.invoke_text_embedding(
                        texts=batch_texts, input_type=EmbeddingInputType.DOCUMENT
                    )

                    # Each vector belongs to a specific text. A vector that cannot be used
                    # is dropped where it was produced, so collecting the usable vectors in a
                    # separate list and zipping that list with the indices afterwards would
                    # pair every later text with its neighbour's vector.
                    batch_indices = embedding_queue_indices[i : i + len(batch_texts)]
                    for queue_index, vector in zip(batch_indices, embedding_result.embeddings, strict=False):
                        try:
                            # FIXME: type ignore for numpy here
                            normalized_embedding = (vector / np.linalg.norm(vector)).tolist()  # type: ignore
                            # stackoverflow best way: https://stackoverflow.com/questions/20319813/how-to-check-list-containing-nan
                            if np.isnan(normalized_embedding).any():
                                # for issue #11827  float values are not json compliant
                                logger.warning("Normalized embedding is nan: %s", normalized_embedding)
                                continue
                            text_embeddings[queue_index] = normalized_embedding
                        except Exception:
                            logger.exception("Failed transform embedding")
                vectors: dict[str, list[float]] = {}
                for index in embedding_queue_indices:
                    if text_embeddings[index] is not None:
                        vectors.setdefault(keys[index], text_embeddings[index])
                self._cache.store(self._model_instance.provider, self._model_instance.model_name, vectors)
            except Exception as ex:
                logger.exception("Failed to embed documents")
                raise ex

        return text_embeddings

    @override
    def embed_multimodal_documents(self, multimodel_documents: list[dict[str, Any]]) -> list[list[float]]:
        """Embed file documents."""
        keys = [document["file_id"] for document in multimodel_documents]
        cached = self._cache.load(self._model_instance.provider, self._model_instance.model_name, keys)
        multimodel_embeddings: list[Any] = [cached.get(key) for key in keys]
        embedding_queue_indices = [index for index, key in enumerate(keys) if key not in cached]
        if embedding_queue_indices:
            embedding_queue_multimodel_documents = [multimodel_documents[i] for i in embedding_queue_indices]
            try:
                model_type_instance = cast(TextEmbeddingModel, self._model_instance.model_type_instance)
                model_schema = model_type_instance.get_model_schema(
                    self._model_instance.model_name, self._model_instance.credentials
                )
                max_chunks = (
                    model_schema.model_properties[ModelPropertyKey.MAX_CHUNKS]
                    if model_schema and ModelPropertyKey.MAX_CHUNKS in model_schema.model_properties
                    else 1
                )
                for i in range(0, len(embedding_queue_multimodel_documents), max_chunks):
                    batch_multimodel_documents = embedding_queue_multimodel_documents[i : i + max_chunks]

                    embedding_result = self._model_instance.invoke_multimodal_embedding(
                        multimodel_documents=batch_multimodel_documents,
                        input_type=EmbeddingInputType.DOCUMENT,
                    )

                    # Each vector belongs to a specific file. A vector that cannot be used is
                    # dropped where it was produced; collecting the usable vectors separately
                    # and zipping them with the indices afterwards would shift every later file.
                    batch_indices = embedding_queue_indices[i : i + len(batch_multimodel_documents)]
                    for queue_index, vector in zip(batch_indices, embedding_result.embeddings, strict=False):
                        try:
                            # FIXME: type ignore for numpy here
                            normalized_embedding = (vector / np.linalg.norm(vector)).tolist()  # type: ignore
                            # stackoverflow best way: https://stackoverflow.com/questions/20319813/how-to-check-list-containing-nan
                            if np.isnan(normalized_embedding).any():
                                # for issue #11827  float values are not json compliant
                                logger.warning("Normalized embedding is nan: %s", normalized_embedding)
                                continue
                            multimodel_embeddings[queue_index] = normalized_embedding
                        except Exception:
                            logger.exception("Failed transform embedding")
                vectors: dict[str, list[float]] = {}
                for index in embedding_queue_indices:
                    if multimodel_embeddings[index] is not None:
                        vectors.setdefault(keys[index], multimodel_embeddings[index])
                self._cache.store(self._model_instance.provider, self._model_instance.model_name, vectors)
            except Exception as ex:
                logger.exception("Failed to embed documents")
                raise ex

        return multimodel_embeddings

    @override
    def embed_query(self, text: str) -> list[float]:
        """Embed query text."""
        # use doc embedding cache or store if not exists
        hash = helper.generate_text_hash(text)
        embedding_cache_key = self._query_cache_key(
            self._model_instance.provider, self._model_instance.model_name, hash
        )
        cached_embedding = self.get_cached_query_embedding(
            self._model_instance.provider, self._model_instance.model_name, text
        )
        if cached_embedding is not None:
            return cached_embedding
        try:
            embedding_result = self._model_instance.invoke_text_embedding(
                texts=[text], input_type=EmbeddingInputType.QUERY
            )

            embedding_results = embedding_result.embeddings[0]
            # FIXME: type ignore for numpy here
            embedding_results = (embedding_results / np.linalg.norm(embedding_results)).tolist()  # type: ignore
            if np.isnan(embedding_results).any():
                raise ValueError("Normalized embedding is nan please try again")
        except Exception as ex:
            if dify_config.DEBUG:
                logger.exception("Failed to embed query text '%s...(%s chars)'", text[:10], len(text))
            raise ex

        try:
            # encode embedding to base64
            embedding_vector = np.array(embedding_results)
            vector_bytes = embedding_vector.tobytes()
            # Transform to Base64
            encoded_vector = base64.b64encode(vector_bytes)
            # Transform to string
            encoded_str = encoded_vector.decode("utf-8")
            redis_client.setex(embedding_cache_key, self.QUERY_CACHE_TTL, encoded_str)
        except Exception as ex:
            if dify_config.DEBUG:
                logger.exception(
                    "Failed to add embedding to redis for the text '%s...(%s chars)'", text[:10], len(text)
                )
            raise ex

        return embedding_results  # type: ignore

    @override
    def embed_multimodal_query(self, multimodel_document: dict[str, Any]) -> list[float]:
        """Embed multimodal documents."""
        # use doc embedding cache or store if not exists
        file_id = multimodel_document["file_id"]
        embedding_cache_key = f"{self._model_instance.provider}_{self._model_instance.model_name}_{file_id}"
        embedding = redis_client.get(embedding_cache_key)
        if embedding:
            redis_client.expire(embedding_cache_key, 600)
            decoded_embedding = np.frombuffer(base64.b64decode(embedding), dtype="float")
            return [float(x) for x in decoded_embedding]
        try:
            embedding_result = self._model_instance.invoke_multimodal_embedding(
                multimodel_documents=[multimodel_document], input_type=EmbeddingInputType.QUERY
            )

            embedding_results = embedding_result.embeddings[0]
            # FIXME: type ignore for numpy here
            embedding_results = (embedding_results / np.linalg.norm(embedding_results)).tolist()  # type: ignore
            if np.isnan(embedding_results).any():
                raise ValueError("Normalized embedding is nan please try again")
        except Exception as ex:
            if dify_config.DEBUG:
                logger.exception("Failed to embed multimodal document '%s'", multimodel_document["file_id"])
            raise ex

        try:
            # encode embedding to base64
            embedding_vector = np.array(embedding_results)
            vector_bytes = embedding_vector.tobytes()
            # Transform to Base64
            encoded_vector = base64.b64encode(vector_bytes)
            # Transform to string
            encoded_str = encoded_vector.decode("utf-8")
            redis_client.setex(embedding_cache_key, 600, encoded_str)
        except Exception as ex:
            if dify_config.DEBUG:
                logger.exception(
                    "Failed to add embedding to redis for the multimodal document '%s'", multimodel_document["file_id"]
                )
            raise ex

        return embedding_results  # type: ignore
