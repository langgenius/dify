from collections.abc import Mapping
from typing import Any

from sqlalchemy.orm import Session

from core.app.apps.pipeline.pipeline_generator import PipelineGenerator
from core.app.entities.app_invoke_entities import InvokeFrom
from models.dataset import Pipeline
from models.model import Account, EndUser
from models.workflow import Workflow
from repositories.knowledge.document_repository import prepare_pipeline_document
from repositories.knowledge.pipeline_query_repository import get_pipeline_dataset, get_pipeline_workflow
from services.knowledge.entities.resource_scope import DatasetRef


class PipelineGenerateService:
    @classmethod
    def generate(
        cls,
        pipeline: Pipeline,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        streaming: bool = True,
        *,
        session: Session,
        generator: PipelineGenerator,
        published: bool | None = None,
        credential_actor_id: str | None = None,
    ):
        """
        Pipeline Content Generate
        :param pipeline: pipeline
        :param user: user
        :param args: args
        :param invoke_from: invoke from
        :param streaming: streaming
        :return:
        """
        workflow = cls._get_workflow(pipeline, invoke_from, session, published=published)
        if invoke_from == InvokeFrom.DEBUGGER and "original_document_id" in args:
            args = {k: v for k, v in args.items() if k != "original_document_id"}
        if original_document_id := args.get("original_document_id"):
            dataset = get_pipeline_dataset(pipeline, session)
            if dataset is None or dataset.tenant_id != pipeline.tenant_id:
                raise ValueError("Pipeline dataset is required")
            dataset_ref = DatasetRef(tenant_id=dataset.tenant_id, dataset_id=dataset.id)
            document_ref = dataset_ref.document(original_document_id)
            prepare_pipeline_document(document_ref, session=session)
        return PipelineGenerator.convert_to_event_stream(
            generator.generate(
                session=session,
                pipeline=pipeline,
                workflow=workflow,
                user=user,
                args=args,
                invoke_from=invoke_from,
                streaming=streaming,
                call_depth=0,
                workflow_thread_pool_id=None,
                credential_actor_id=credential_actor_id,
            ),
        )

    @classmethod
    def generate_single_iteration(
        cls,
        pipeline: Pipeline,
        user: Account,
        node_id: str,
        args: Any,
        session: Session,
        streaming: bool = True,
        *,
        generator: PipelineGenerator,
    ):
        workflow = cls._get_workflow(pipeline, InvokeFrom.DEBUGGER, session)
        return PipelineGenerator.convert_to_event_stream(
            generator.single_iteration_generate(
                pipeline=pipeline,
                workflow=workflow,
                node_id=node_id,
                user=user,
                args=args,
                streaming=streaming,
                session=session,
            )
        )

    @classmethod
    def generate_single_loop(
        cls,
        pipeline: Pipeline,
        user: Account,
        node_id: str,
        args: Any,
        session: Session,
        streaming: bool = True,
        *,
        generator: PipelineGenerator,
    ):
        workflow = cls._get_workflow(pipeline, InvokeFrom.DEBUGGER, session)
        return PipelineGenerator.convert_to_event_stream(
            generator.single_loop_generate(
                pipeline=pipeline,
                workflow=workflow,
                node_id=node_id,
                user=user,
                args=args,
                streaming=streaming,
                session=session,
            )
        )

    @classmethod
    def _get_workflow(
        cls, pipeline: Pipeline, invoke_from: InvokeFrom, session: Session, *, published: bool | None = None
    ) -> Workflow:
        """
        Get workflow
        :param pipeline: pipeline
        :param invoke_from: invoke from
        :return:
        """
        if published is None:
            published = invoke_from != InvokeFrom.DEBUGGER
        workflow = get_pipeline_workflow(pipeline, session, published=published)
        if workflow is None:
            raise ValueError("Workflow not published" if published else "Workflow not initialized")
        return workflow
