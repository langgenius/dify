from pytest_mock import MockerFixture

import core.app.apps.pipeline.pipeline_config_manager as module
from core.app.apps.pipeline.pipeline_config_manager import PipelineConfigManager
from models.dataset import Pipeline
from models.model import AppMode
from models.workflow import WorkflowType
from tests.helpers.unit.model_factories import make_workflow


def test_get_pipeline_config() -> None:
    pipeline = Pipeline(tenant_id="tenant", name="Pipeline", description="")
    pipeline.id = "pipe1"
    workflow = make_workflow(
        workflow_id="wf1",
        tenant_id="tenant",
        app_id="pipe1",
        workflow_type=WorkflowType.RAG_PIPELINE,
        created_by="user",
        rag_pipeline_variables=[
            {"variable": "own", "belong_to_node_id": "start", "type": "text-input", "label": "Own"},
            {"variable": "foreign", "belong_to_node_id": "other", "type": "text-input", "label": "Foreign"},
            {"variable": "common", "belong_to_node_id": "shared", "type": "text-input", "label": "Common"},
        ],
    )

    result = PipelineConfigManager.get_pipeline_config(pipeline=pipeline, workflow=workflow, start_node_id="start")

    assert result.tenant_id == "tenant"
    assert result.app_id == "pipe1"
    assert result.workflow_id == "wf1"
    assert result.app_mode == AppMode.RAG_PIPELINE
    assert [variable.variable for variable in result.rag_pipeline_variables] == ["own", "common"]


def test_config_validate_filters_related_keys(mocker: MockerFixture) -> None:
    config = {
        "file_upload": {"enabled": True},
        "tts": {"enabled": True},
        "moderation": {"enabled": True},
        "extra": "drop",
    }

    mocker.patch.object(
        module.FileUploadConfigManager,
        "validate_and_set_defaults",
        return_value=(config, ["file_upload"]),
    )
    mocker.patch.object(
        module.TextToSpeechConfigManager,
        "validate_and_set_defaults",
        return_value=(config, ["tts"]),
    )
    mocker.patch.object(
        module.SensitiveWordAvoidanceConfigManager,
        "validate_and_set_defaults",
        return_value=(config, ["moderation"]),
    )

    filtered = PipelineConfigManager.config_validate("tenant", config)

    assert set(filtered.keys()) == {"file_upload", "tts", "moderation"}
