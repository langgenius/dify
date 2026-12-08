"""Integration coverage for persisted empty RAG pipeline dataset responses."""

from inspect import unwrap

from flask import Flask
from sqlalchemy.orm import Session

from controllers.console.datasets.rag_pipeline.rag_pipeline_datasets import CreateEmptyRagPipelineDatasetApi
from machinery.context import RequestContext
from models.account import Account, Tenant, TenantAccountJoin, TenantAccountRole
from models.dataset import Dataset, DatasetPermissionEnum, DatasetRuntimeMode, Pipeline


def test_create_empty_rag_pipeline_dataset_serializes_persisted_models(
    flask_app_with_containers: Flask,
    db_session_with_containers: Session,
) -> None:
    account = Account(name="Dataset Editor", email="dataset-editor@example.com")
    tenant = Tenant(name="Dataset workspace")
    membership = TenantAccountJoin(tenant_id=tenant.id, account_id=account.id, role=TenantAccountRole.EDITOR)
    db_session_with_containers.add_all([account, tenant, membership])
    db_session_with_containers.commit()
    context = RequestContext("create", None, account.id, tenant.id)
    with flask_app_with_containers.test_request_context("/"):
        response, status = unwrap(CreateEmptyRagPipelineDatasetApi.post)(CreateEmptyRagPipelineDatasetApi(), context)

    assert status == 201
    dataset = db_session_with_containers.get_one(Dataset, response["id"])
    pipeline = db_session_with_containers.get_one(Pipeline, response["pipeline_id"])
    assert dataset.pipeline_id == pipeline.id
    assert dataset.tenant_id == pipeline.tenant_id == tenant.id
    assert dataset.created_by == account.id
    assert dataset.permission == DatasetPermissionEnum.ONLY_ME
    assert response["runtime_mode"] == dataset.runtime_mode == DatasetRuntimeMode.RAG_PIPELINE
