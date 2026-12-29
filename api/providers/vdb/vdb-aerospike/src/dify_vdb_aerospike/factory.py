"""Dify ``AbstractVectorFactory`` for the Aerospike provider.

``init_vector`` reads through the caller-owned session when provided, without
committing, rolling back, or closing it. Otherwise it uses a short-lived
session for binding lookup. Adapters connect to Aerospike lazily.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, override

from sqlalchemy import select

from core.db.session_factory import session_factory
from core.rag.datasource.vdb.vector_factory import AbstractVectorFactory
from dify_vdb_aerospike.aerospike_vector import VECTOR_TYPE, AerospikeVector
from models.dataset import Dataset, DatasetCollectionBinding

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from core.rag.embedding.embedding_base import Embeddings


class AerospikeVectorFactory(AbstractVectorFactory):
    @override
    def init_vector(
        self, dataset: Dataset, attributes: list, embeddings: Embeddings | None, *, session: Session | None = None
    ) -> AerospikeVector:
        """Resolve a dataset's collection and return an adapter without connecting to Aerospike.

        A supplied session must be usable and may contain a binding not yet
        committed. Without one, look up a committed binding in a short-lived
        session. A missing binding raises before updating the dataset's index
        structure. The caller retains ownership of any supplied session.
        """
        binding_id = dataset.collection_binding_id
        index_struct = dataset.index_struct_dict
        if binding_id:
            stmt = select(DatasetCollectionBinding.collection_name).where(DatasetCollectionBinding.id == binding_id)
            if session is not None:
                collection_name = session.execute(stmt).scalar_one_or_none()
            else:
                with session_factory.create_session() as lookup_session:
                    collection_name = lookup_session.execute(stmt).scalar_one_or_none()
            if collection_name is None:
                raise ValueError("Dataset Collection Bindings does not exist!")
        elif index_struct:
            collection_name = index_struct["vector_store"]["class_prefix"]
        else:
            collection_name = Dataset.gen_collection_name_by_id(dataset.id)

        if not index_struct:
            dataset.index_struct = json.dumps(self.gen_index_struct_dict(VECTOR_TYPE, collection_name))
        return AerospikeVector(collection_name, dataset_id=dataset.id)
