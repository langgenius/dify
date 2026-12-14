from dataclasses import asdict

import pytest
from pydantic import ValidationError
from sqlalchemy.orm import Session

from core.workflow.llm_environment_variable import LLMEnvironmentVariable
from fields import workflow_fields
from graphon.variables import SecretVariable, StringVariable
from graphon.variables.variables import RAGPipelineVariable
from repositories.workflow.definition_repository import workflow_record
from tests.helpers.unit.model_factories import make_account, make_workflow


@pytest.fixture(autouse=True)
def _identity_workflow_encryption(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep variable serialization focused on ORM behavior, not the external key provider."""

    monkeypatch.setattr(workflow_fields.encrypter, "encrypt_token", lambda *, token, **_kwargs: token)
    monkeypatch.setattr(workflow_fields.encrypter, "decrypt_token", lambda *, token, **_kwargs: token)


def test_pipeline_variable_response_accepts_legacy_file_field_names() -> None:
    response = workflow_fields.PipelineVariableResponse.model_validate(
        {
            "label": "Query",
            "variable": "query",
            "type": "single-file",
            "belong_to_node_id": "shared",
            "max_length": 0,
            "required": False,
            "unit": "",
            "default_value": "",
            "options": [],
            "placeholder": "",
            "tooltips": "",
            "allowed_file_types": [],
            "allow_file_extension": [".txt"],
            "allow_file_upload_methods": ["remote_url"],
        }
    ).model_dump(mode="json")

    assert response["allowed_file_extensions"] == [".txt"]
    assert response["allowed_file_upload_methods"] == ["remote_url"]


def test_pipeline_variable_response_accepts_explicit_null_optional_fields() -> None:
    pipeline_variable = RAGPipelineVariable.model_validate(
        {
            "label": "Query",
            "variable": "query",
            "type": "text-input",
            "belong_to_node_id": "shared",
            "max_length": None,
            "unit": None,
            "default_value": None,
            "options": None,
            "placeholder": None,
            "tooltips": None,
            "allowed_file_types": None,
            "allowed_file_extensions": None,
            "allowed_file_upload_methods": None,
        }
    ).model_dump(mode="json")

    response = workflow_fields.PipelineVariableResponse.model_validate(pipeline_variable).model_dump(mode="json")

    assert response["max_length"] is None
    assert response["allowed_file_types"] is None
    assert response["allowed_file_extensions"] is None
    assert response["allowed_file_upload_methods"] is None


def test_workflow_response_masks_secret_environment_variables(sqlite_session: Session) -> None:
    workflow = make_workflow(
        environment_variables=[
            SecretVariable(id="env-secret", name="API_KEY", value="plain-token", selector=["env", "API_KEY"]),
            StringVariable(id="env-string", name="REGION", value="us-east-1", selector=["env", "REGION"]),
        ]
    )
    sqlite_session.add_all([make_account(), workflow])
    sqlite_session.commit()

    record = workflow_record(workflow, sqlite_session)
    sqlite_session.close()
    response = workflow_fields.WorkflowResponse.model_validate(
        record,
        from_attributes=True,
    ).model_dump(mode="json")

    assert response["environment_variables"] == [
        {
            "id": "env-secret",
            "name": "API_KEY",
            "value": workflow_fields.encrypter.full_mask_token(),
            "value_type": "secret",
            "description": "",
        },
        {
            "id": "env-string",
            "name": "REGION",
            "value": "us-east-1",
            "value_type": "string",
            "description": "",
        },
    ]


def test_workflow_response_preserves_llm_environment_variable_type(sqlite_session: Session) -> None:
    workflow = make_workflow(
        environment_variables=[
            LLMEnvironmentVariable(
                id="env-llm",
                name="for_summarize",
                value={"provider": "provider", "name": "model", "mode": "chat"},
                selector=["env", "for_summarize"],
            )
        ]
    )
    sqlite_session.add_all([make_account(), workflow])
    sqlite_session.commit()

    record = workflow_record(workflow, sqlite_session)
    sqlite_session.close()
    response = workflow_fields.WorkflowResponse.model_validate(
        record,
        from_attributes=True,
    ).model_dump(mode="json")

    assert response["environment_variables"] == [
        {
            "id": "env-llm",
            "name": "for_summarize",
            "value": {"provider": "provider", "name": "model", "mode": "chat"},
            "value_type": "llm",
            "description": "",
        }
    ]


def test_workflow_response_rejects_invalid_environment_variable_dict(sqlite_session: Session) -> None:
    data = asdict(workflow_record(make_workflow(), sqlite_session))
    data["environment_variables"] = [{"value_type": "not-a-segment-type"}]
    sqlite_session.close()
    with pytest.raises(ValidationError):
        workflow_fields.WorkflowResponse.model_validate(data)
