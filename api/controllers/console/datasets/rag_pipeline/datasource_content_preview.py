from typing import Any

from flask_restx import Resource
from pydantic import BaseModel

from controllers.common.schema import register_schema_models
from controllers.console import console_ns
from controllers.console.datasets.rag_pipeline.workflow_admission import pipeline_edit, workflow_errors
from controllers.console.wraps import validate_request
from extensions.ext_application_services import application_services
from libs.uuid_utils import UUIDStrOrEmpty
from services.rag_pipeline.entity.workflow import PipelineScope


class DatasourceContentPreviewPayload(BaseModel):
    inputs: dict[str, Any]
    datasource_type: str
    credential_id: UUIDStrOrEmpty | None = None


register_schema_models(console_ns, DatasourceContentPreviewPayload)


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflows/published/datasource/nodes/<string:node_id>/preview")
class DataSourceContentPreviewApi(Resource):
    method_decorators = [workflow_errors]

    @console_ns.expect(console_ns.models[DatasourceContentPreviewPayload.__name__])
    @console_ns.response(200, "Success")
    @pipeline_edit
    def post(self, scope: PipelineScope, node_id: str):
        """Run datasource content preview"""
        payload = validate_request(DatasourceContentPreviewPayload)
        return application_services().knowledge.pipeline.runs.preview(
            scope, node_id, payload.inputs, payload.datasource_type, payload.credential_id
        ), 200
