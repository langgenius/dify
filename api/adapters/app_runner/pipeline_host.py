"""Host capabilities for datasource providers and knowledge indexing."""

import json
from collections.abc import Iterator
from contextlib import nullcontext

from flask import Flask
from sqlalchemy.orm import Session, sessionmaker

from graphon.workflow_type_encoder import WorkflowRuntimeTypeConverter
from repositories.pipeline_runtime import pipeline_operation
from services.app_runtime import Run


def build_pipeline_handler(sessions: sessionmaker[Session], app: Flask | None):
    def handle(run: Run, node_id: str, kind: str, inputs: dict) -> Iterator[bytes]:
        with app.app_context() if app else nullcontext():
            with sessions() as session:
                scope, data = pipeline_operation(session, run, node_id, kind)
            converter = WorkflowRuntimeTypeConverter()
            if kind == "datasource":
                for payload in _datasource(sessions, run, node_id, scope, data):
                    yield json.dumps(converter.to_json_encodable(payload), allow_nan=False).encode()
            else:
                result = _index(sessions, scope, data, inputs["chunks"])
                yield json.dumps(converter.to_json_encodable(result), allow_nan=False).encode()

    return handle


def _datasource(sessions, run: Run, node_id: str, scope: dict, data: dict) -> Iterator[dict]:
    from core.datasource.datasource_manager import DatasourceManager
    from core.datasource.entities.datasource_entities import DatasourceProviderType
    from core.workflow.file_reference import resolve_local_file_record_id
    from core.workflow.nodes.datasource.entities import (
        DatasourceNodeData,
        DatasourceParameter,
        OnlineDriveDownloadFileParam,
    )
    from extensions.application_services.data_sources import build_data_source_credentials
    from graphon.node_events import StreamChunkEvent
    from graphon.runtime import VariablePool

    cfg = DatasourceNodeData.model_validate(data)
    tenant = run.revision.tenant_id
    info = dict(scope["datasource_info"])
    kind = DatasourceProviderType(scope["datasource_type"])
    if cfg.provider_type != kind:
        raise ValueError("Datasource provider mismatch")
    provider = f"{cfg.plugin_id}/{cfg.provider_name}"
    name = cfg.datasource_name or ""
    info["icon"] = DatasourceManager.get_icon_url(provider, tenant, name, kind.value)
    if kind == DatasourceProviderType.WEBSITE_CRAWL:
        outputs = {**info, "datasource_type": kind}
    elif kind == DatasourceProviderType.LOCAL_FILE:
        file_id = resolve_local_file_record_id(info)
        if not file_id:
            raise ValueError("Missing pipeline upload")
        file = DatasourceManager.get_upload_file_by_id(file_id=file_id, tenant_id=tenant)
        outputs = {"file": file, "datasource_type": kind}
    elif kind in (DatasourceProviderType.ONLINE_DOCUMENT, DatasourceProviderType.ONLINE_DRIVE):
        credentials = build_data_source_credentials(database_client=sessions).actor.resolve_pipeline_node(
            tenant,
            cfg.provider_name,
            cfg.plugin_id,
            info.get("credential_id"),
            actor_id=run.end_user_id if scope["credential_actor"] else None,
        )
        document = kind == DatasourceProviderType.ONLINE_DOCUMENT
        for event in DatasourceManager.stream_node_events(
            node_id=node_id,
            user_id=run.end_user_id,
            tenant_id=tenant,
            datasource_name=name,
            datasource_type=kind.value,
            provider_id=provider,
            credentials=credentials,
            parameters_for_log=info,
            datasource_info=info,
            variable_pool=VariablePool(),
            datasource_param=DatasourceParameter(
                workspace_id=info.get("workspace_id", ""),
                page_id=info.get("page", {}).get("page_id", ""),
                type=info.get("page", {}).get("type", ""),
            )
            if document
            else None,
            online_drive_request=None
            if document
            else OnlineDriveDownloadFileParam(id=info.get("id", ""), bucket=info.get("bucket", "")),
        ):
            if isinstance(event, StreamChunkEvent):
                yield {"chunk": event.chunk, "selector": list(event.selector), "is_final": event.is_final}
            else:
                yield {"outputs": event.node_run_result.outputs, "inputs": info, "metadata": {"datasource_info": info}}
        return
    else:
        raise ValueError("Unsupported datasource")
    yield {"outputs": outputs, "inputs": info, "metadata": {"datasource_info": info}}


def _index(sessions, scope: dict, data: dict, chunks: object):
    from core.rag.index_processor.index_processor import IndexProcessor
    from core.workflow.nodes.knowledge_index.entities import KnowledgeIndexNodeData
    from services.file_adapters import build_file_service
    from services.knowledge.indexing.adapters.execution import PipelineSummaryIndexDispatcher

    cfg = KnowledgeIndexNodeData.model_validate(data)
    processor = IndexProcessor(files=build_file_service(session_factory=sessions))
    dataset, document = scope["dataset_id"], scope["document_id"]
    with sessions() as session:
        if scope["invoke_from"] == "debugger":
            return processor.get_preview_output(
                chunks,
                dataset,
                document,
                cfg.chunk_structure,
                cfg.summary_index_setting,
                session=session,
            ).model_dump(exclude_none=True)
        result = processor.index_and_clean(
            dataset,
            document,
            scope["original_document_id"],
            chunks,
            scope["batch"],
            cfg.summary_index_setting,
            session=session,
        )
        session.commit()
    PipelineSummaryIndexDispatcher().generate_and_vectorize_summary(dataset, document, False, cfg.summary_index_setting)
    return result
