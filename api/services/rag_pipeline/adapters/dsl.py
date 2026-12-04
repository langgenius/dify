"""Transaction boundary for admitted console pipeline DSL operations."""

import logging
from collections.abc import Callable
from contextlib import ExitStack

from redis.exceptions import RedisError
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from extensions.ext_redis import RedisClientWrapper
from machinery.context import RequestContext
from models.account import Account
from repositories.knowledge.pipeline_query_repository import (
    read_pipeline_export,
    require_pipeline,
    require_pipeline_actor,
)
from services.enterprise.rbac_service import try_sync_creator_access_policy_member_bindings
from services.entities.dsl_entities import CheckDependenciesResult, ImportStatus
from services.entities.knowledge_entities.rag_pipeline_entities import IconInfo, RagPipelineImportInfo
from services.knowledge.datasets.contracts import DatasetCreationRecoveryError
from services.rag_pipeline.entity.workflow import PipelineScope
from services.rag_pipeline.pipeline_template.shared_dsl import ParameterTypes
from services.rag_pipeline.rag_pipeline_dsl_service import (
    IMPORT_INFO_REDIS_EXPIRY,
    IMPORT_INFO_REDIS_KEY_PREFIX,
    RagPipelineDslService,
)
from services.rbac.contracts import RBACResourceType

logger = logging.getLogger(__name__)


class ConsolePipelineDsl:
    def __init__(
        self,
        sessions: sessionmaker[Session],
        redis: RedisClientWrapper,
        initialize_private_dataset: Callable[[RequestContext, str], object],
        parameters_for_workspace: Callable[[str], ParameterTypes],
    ) -> None:
        self._sessions = sessions
        self._redis = redis
        self._initialize_private_dataset = initialize_private_dataset
        self._parameters_for_workspace = parameters_for_workspace

    def import_pipeline(
        self,
        context: RequestContext,
        *,
        pipeline_id: str | None = None,
        dataset_id: str | None = None,
        mode: str,
        yaml_content: str | None,
        yaml_url: str | None = None,
        name: str | None = None,
        template_icon: IconInfo | None = None,
    ) -> RagPipelineImportInfo:
        """Import the admitted target, checking its binding again when writing the workflow."""
        return self._write(
            context,
            lambda service, actor: service.import_rag_pipeline(
                account=actor,
                pipeline_id=pipeline_id,
                expected_dataset_id=dataset_id,
                import_mode=mode,
                yaml_content=yaml_content,
                yaml_url=yaml_url,
                dataset_name=name,
                icon_info=template_icon,
            ),
        )

    def confirm(
        self, context: RequestContext, import_id: str, authorize_target: Callable[[str | None, bool], str | None]
    ) -> RagPipelineImportInfo:
        """Reauthorize the target recovered from the requesting actor's pending import."""
        key = f"{IMPORT_INFO_REDIS_KEY_PREFIX}{import_id}"
        lease = self._redis.lock(
            f"{key}:confirm:{context.account_id}", timeout=IMPORT_INFO_REDIS_EXPIRY, blocking=False
        )
        if not lease.acquire():
            return RagPipelineImportInfo(
                id=import_id, status=ImportStatus.FAILED, error="Import confirmation in progress"
            )
        with ExitStack() as rollback:
            rollback.callback(lease.release)

            def consume() -> None:
                # Keep the lease until expiry if Redis loses the post-commit acknowledgement.
                rollback.pop_all()
                try:
                    self._redis.delete(key)
                    lease.release()
                except RedisError:
                    logger.exception("Failed to clear committed pipeline confirmation")

            return self._write(
                context,
                lambda service, actor: service.confirm_import(
                    import_id=import_id, account=actor, authorize_target=authorize_target
                ),
                on_commit=consume,
                on_unknown_commit=rollback.pop_all,
            )

    def _write(
        self,
        context: RequestContext,
        operation: Callable[[RagPipelineDslService, Account], RagPipelineImportInfo],
        *,
        on_commit: Callable[[], None] | None = None,
        on_unknown_commit: Callable[[], object] | None = None,
    ) -> RagPipelineImportInfo:
        """Commit accepted imports before syncing creator access. Roll back failed imports on session close."""
        with self._sessions() as session:
            actor = require_pipeline_actor(session, context)
        with self._sessions() as session:
            result = operation(RagPipelineDslService(session, redis=self._redis), actor)
            if result.status != ImportStatus.FAILED:
                try:
                    session.commit()
                except DBAPIError as exc:
                    if exc.connection_invalidated and on_unknown_commit is not None:
                        on_unknown_commit()
                    raise
        if result.status not in {ImportStatus.COMPLETED, ImportStatus.COMPLETED_WITH_WARNINGS}:
            return result
        if result.dataset_created and result.dataset_id:
            if result.private_template:
                try:
                    self._initialize_private_dataset(context, result.dataset_id)
                except DatasetCreationRecoveryError:
                    if on_unknown_commit:
                        on_unknown_commit()
                    raise
            else:
                try_sync_creator_access_policy_member_bindings(
                    context.active_workspace_id, context.account_id, RBACResourceType.DATASET, result.dataset_id
                )
        if on_commit:
            on_commit()
        return result

    def export(self, scope: PipelineScope, *, include_secret: bool) -> str:
        """Export only a workflow still bound to the admitted dataset."""
        dataset, workflow, description = read_pipeline_export(scope, published=False, sessions=self._sessions)
        return RagPipelineDslService.export_workflow(
            dataset,
            workflow,
            description=description,
            include_secret=include_secret,
            resolve=self._parameters_for_workspace(dataset.tenant_id),
        )

    def dependencies(self, scope: PipelineScope) -> CheckDependenciesResult:
        """Resolve dependencies for the admitted pipeline."""
        with self._sessions() as session:
            pipeline = require_pipeline(session, scope)
            session.refresh(pipeline, ["dsl_dependency_check"])
            session.expunge(pipeline)
        return RagPipelineDslService.check_dependencies(pipeline=pipeline, redis=self._redis)
