"""Integration coverage for customized pipeline template persistence."""

from inspect import unwrap
from uuid import uuid4

import yaml
from flask import Flask
from sqlalchemy.orm import Session

from controllers.console.datasets.rag_pipeline.rag_pipeline import CustomizedPipelineTemplateApi
from machinery.context import RequestContext
from models.dataset import PipelineCustomizedTemplate


def test_export_customized_pipeline_template_from_database(
    flask_app_with_containers: Flask,
    db_session_with_containers: Session,
) -> None:
    api = CustomizedPipelineTemplateApi()
    template = PipelineCustomizedTemplate(
        tenant_id=str(uuid4()),
        name="Test Template",
        description="Test",
        chunk_structure="hierarchical",
        icon={"icon": "📘"},
        position=0,
        yaml_content=yaml.safe_dump(
            {
                "workflow": {
                    "graph": {"nodes": []},
                    "environment_variables": [{"name": "token", "value_type": "secret", "value": "private-value"}],
                }
            }
        ),
        install_count=0,
        language="en-US",
        created_by=str(uuid4()),
    )
    db_session_with_containers.add(template)
    db_session_with_containers.commit()
    db_session_with_containers.expire_all()

    with flask_app_with_containers.test_request_context("/"):
        context = RequestContext("export", None, template.created_by, template.tenant_id)
        response, status = unwrap(CustomizedPipelineTemplateApi.post)(api, context, template.id)

    assert status == 200
    assert yaml.safe_load(response["data"])["workflow"] == {
        "graph": {"nodes": []},
        "environment_variables": [{"name": "token", "value_type": "secret", "value": ""}],
    }
