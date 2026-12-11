"""Redis records of knowledge pipeline DSL imports.

Two short-lived records, in the formats and under the keys that imports started before a deployment
already use, so both must stay readable across versions:

- a pending import: a document held until its importer confirms it;
- a pipeline's declared dependencies, kept for the dependency check that follows an import.
"""

import logging
from collections.abc import Callable, Sequence
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from redis import RedisError
from redis.lock import Lock

from core.plugin.entities.plugin import PluginDependency
from services.entities.dsl_import_status import ImportMode
from services.rag_pipeline.dsl.contracts import DatasetIconChoice, PendingImportStore, PendingPipelineImport
from services.rag_pipeline.dsl.errors import PendingImportError, PipelineDslDependencyError

logger = logging.getLogger(__name__)

_RECORD_TTL_SECONDS = 10 * 60


class ImportRecordRedis(Protocol):
    """The Redis commands the store issues."""

    def lock(self, name: str, *, timeout: int, blocking: bool) -> Lock: ...

    def get(self, name: str) -> bytes | str | None: ...

    def setex(self, name: str, time: int, value: str) -> object: ...

    def delete(self, *names: str) -> object: ...


class _StoredPendingImport(BaseModel):
    # A refused record is logged; it holds the whole document, secrets included, so it is not printed.
    model_config = ConfigDict(hide_input_in_errors=True)

    tenant_id: str
    account_id: str
    import_mode: ImportMode
    yaml_content: str
    pipeline_id: str | None
    dataset_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    dataset_name: str | None = Field(default=None, exclude_if=lambda value: value is None)
    icon_info: DatasetIconChoice | None = Field(default=None, exclude_if=lambda value: value is None)


class _StoredDependencies(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    dependencies: list[PluginDependency]
    pipeline_id: str | None


# The ``app_`` prefixes are what the pipeline import has always written. Pipeline and app records never
# share a key, so the two services only happen to use the same prefix; it is kept for records already held.
def _pending_import_key(import_id: str) -> str:
    return f"app_import_info:{import_id}"


def _dependencies_key(pipeline_id: str) -> str:
    return f"app_check_dependencies:{pipeline_id}"


class RedisPipelineDslImportStore(PendingImportStore):
    """Pending imports and remembered dependencies. Both expire ten minutes after they are written."""

    def __init__(self, *, redis: ImportRecordRedis) -> None:
        self._redis = redis

    def acquire_confirmation(self, import_id: str, account_id: str) -> Callable[[], None] | None:
        """Keep competing confirmations out until released or the pending document expires."""
        lock = self._redis.lock(
            f"{_pending_import_key(import_id)}:confirm:{account_id}", timeout=_RECORD_TTL_SECONDS, blocking=False
        )
        if not lock.acquire():
            return None

        def release() -> None:
            try:
                lock.release()
            except RedisError:
                logger.exception("Failed to release pipeline confirmation %s", import_id)

        return release

    def hold(self, import_id: str, pending: PendingPipelineImport) -> None:
        record = _StoredPendingImport(
            tenant_id=pending.workspace_id,
            account_id=pending.account_id,
            import_mode=pending.mode,
            yaml_content=pending.yaml_content,
            pipeline_id=pending.target_pipeline_id,
            dataset_id=pending.expected_dataset_id,
            dataset_name=pending.dataset_name,
            icon_info=pending.icon,
        )
        self._redis.setex(_pending_import_key(import_id), _RECORD_TTL_SECONDS, record.model_dump_json())

    def load(self, import_id: str) -> PendingPipelineImport | None:
        stored = self._redis.get(_pending_import_key(import_id))
        if not stored:
            return None
        try:
            record = _StoredPendingImport.model_validate_json(stored)
        except ValidationError as error:
            raise PendingImportError("Invalid import information") from error
        return PendingPipelineImport(
            workspace_id=record.tenant_id,
            account_id=record.account_id,
            mode=record.import_mode,
            yaml_content=record.yaml_content,
            target_pipeline_id=record.pipeline_id,
            expected_dataset_id=record.dataset_id,
            dataset_name=record.dataset_name,
            icon=record.icon_info,
        )

    def consume(self, import_id: str) -> None:
        try:
            self._redis.delete(_pending_import_key(import_id))
        except RedisError as error:
            raise PendingImportError("Failed to remove the confirmed import information") from error

    def remember_dependencies(self, pipeline_id: str, dependencies: Sequence[PluginDependency]) -> None:
        """Keep a pipeline's declared dependencies. Best effort: a Redis failure is logged, not raised."""
        record = _StoredDependencies(dependencies=list(dependencies), pipeline_id=pipeline_id)
        try:
            self._redis.setex(_dependencies_key(pipeline_id), _RECORD_TTL_SECONDS, record.model_dump_json())
        except RedisError:
            logger.exception("Failed to remember the declared dependencies of pipeline %s", pipeline_id)

    def load_dependencies(self, pipeline_id: str) -> list[PluginDependency]:
        """Return the dependencies remembered for a pipeline. None remembered is an empty list.

        Raises ``PipelineDslDependencyError`` when the stored record cannot be read.
        """
        stored = self._redis.get(_dependencies_key(pipeline_id))
        if not stored:
            return []
        try:
            return _StoredDependencies.model_validate_json(stored).dependencies
        except ValidationError as error:
            raise PipelineDslDependencyError("Invalid dependency information") from error
