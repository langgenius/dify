"""Dify ``AbstractVectorFactory`` for the Aerospike provider.

``init_vector`` never commits, rolls back, or closes the caller-owned session;
it only reads through it, and never connects to Aerospike (adapters connect
lazily on first operation).
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, override

from sqlalchemy import select

from core.rag.datasource.vdb.vector_factory import AbstractVectorFactory
from dify_vdb_aerospike.aerospike_vector import VECTOR_TYPE, AerospikeVector
from extensions.ext_database import db
from models.dataset import Dataset, DatasetCollectionBinding

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from core.rag.embedding.embedding_base import Embeddings


class AerospikeVectorFactory(AbstractVectorFactory):
    @override
    def init_vector(
        self, dataset: Dataset, attributes: list, embeddings: Embeddings | None, *, session: Session | None = None
    ) -> AerospikeVector:
        """Resolve a dataset's collection without connecting or taking ownership of its SQL session."""
        binding_id = dataset.collection_binding_id
        index_struct = dataset.index_struct_dict
        if binding_id:
            stmt = select(DatasetCollectionBinding).where(DatasetCollectionBinding.id == binding_id)
            binding = (session if session is not None else db.session).scalars(stmt).one_or_none()
            if binding is None:
                raise ValueError("Dataset Collection Bindings does not exist!")
            collection_name = binding.collection_name
        elif index_struct:
            collection_name = index_struct["vector_store"]["class_prefix"]
        else:
            collection_name = Dataset.gen_collection_name_by_id(dataset.id)

        if not index_struct:
            dataset.index_struct = json.dumps(self.gen_index_struct_dict(VECTOR_TYPE, collection_name))
        return AerospikeVector(collection_name, dataset_id=dataset.id)
