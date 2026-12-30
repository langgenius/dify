"""Control-plane document operations required by pipeline submission."""

from collections.abc import Mapping, Sequence
from typing import Protocol

from sqlalchemy.orm import Session

from models.dataset import Dataset, Pipeline
from services.knowledge.entities.resource_scope import DocumentRef


class PipelineDocumentStore(Protocol):
    """Knowledge state required by a pipeline run, with explicit session ownership."""

    def get_pipeline_dataset(self, pipeline: Pipeline, *, session: Session, dataset_id: str) -> Dataset | None: ...

    def prepare_pipeline_replacement(self, session: Session, ref: DocumentRef) -> None: ...

    def next_document_position(
        self,
        session: Session,
        *,
        workspace_id: str,
        dataset_id: str,
    ) -> int: ...

    def lock_new_upload_file_references(
        self,
        session: Session,
        *,
        workspace_id: str,
        datasource_type: str,
        payloads: Sequence[Mapping[str, object]],
    ) -> None: ...

    def exists(self, *, workspace_id: str, dataset_id: str, document_id: str) -> bool: ...

    def mark_failed(self, *, workspace_id: str, dataset_id: str, document_id: str, error: str) -> None: ...
