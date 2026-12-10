"""Verify log export schema bounds and latest-task response contracts."""

from uuid import uuid4

import pytest
from pydantic import BaseModel, ValidationError

from controllers.console.agent.log_export import (
    AgentLogExportCreatePayload,
    AgentLogExportLatestTaskResponse,
    AgentLogExportPreviewQuery,
    AgentLogExportStatusResponse,
)
from controllers.console.agent.roster import AgentLogsQuery
from controllers.console.app.conversation import ConversationLogFilterQuery
from controllers.console.app.conversation_log_export import (
    ConversationLogExportCreatePayload,
    ConversationLogExportLatestTaskResponse,
    ConversationLogExportPreviewQuery,
    ConversationLogExportStatusResponse,
)
from controllers.console.app.workflow_app_log import WorkflowAppLogQuery
from controllers.console.app.workflow_log_export import (
    WorkflowLogExportCreatePayload,
    WorkflowLogExportLatestTaskResponse,
    WorkflowLogExportPreviewQuery,
    WorkflowLogExportStatusResponse,
)
from fields.log_export_fields import MAX_LOG_EXPORT_IDENTITY_LABELS, MAX_LOG_FILTER_IDS
from services.entities.log_identity import ConsoleLogIdentitySource


@pytest.mark.parametrize(
    "model_cls",
    [
        ConversationLogFilterQuery,
        ConversationLogExportPreviewQuery,
        ConversationLogExportCreatePayload,
        WorkflowAppLogQuery,
        WorkflowLogExportPreviewQuery,
        WorkflowLogExportCreatePayload,
        AgentLogsQuery,
        AgentLogExportPreviewQuery,
        AgentLogExportCreatePayload,
    ],
)
@pytest.mark.parametrize("field_name", ["end_user_ids", "account_ids"])
def test_log_filter_id_lists_enforce_max_length(model_cls: type[BaseModel], field_name: str) -> None:
    """Reject oversized identity ID lists before they hit SQL IN clauses or Redis task payloads."""
    valid_ids = [str(uuid4()) for _ in range(MAX_LOG_FILTER_IDS)]
    validated = model_cls.model_validate({field_name: valid_ids})
    assert len(validated.model_dump()[field_name]) == MAX_LOG_FILTER_IDS

    with pytest.raises(ValidationError):
        model_cls.model_validate({field_name: [*valid_ids, str(uuid4())]})


@pytest.mark.parametrize("model_cls", [AgentLogExportPreviewQuery, AgentLogExportCreatePayload])
def test_agent_log_export_sources_enforce_max_length(
    model_cls: type[AgentLogExportPreviewQuery | AgentLogExportCreatePayload],
) -> None:
    """Reject oversized Agent source lists."""
    valid_sources = [f"webapp:{uuid4()}" for _ in range(MAX_LOG_FILTER_IDS)]
    validated = model_cls.model_validate({"sources": valid_sources})
    assert len(validated.sources) == MAX_LOG_FILTER_IDS

    with pytest.raises(ValidationError):
        model_cls.model_validate({"sources": [*valid_sources, f"webapp:{uuid4()}"]})


@pytest.mark.parametrize(
    "model_cls",
    [
        ConversationLogExportCreatePayload,
        WorkflowLogExportCreatePayload,
        AgentLogExportCreatePayload,
    ],
)
def test_log_export_identity_labels_enforce_max_length(
    model_cls: type[ConversationLogExportCreatePayload | WorkflowLogExportCreatePayload | AgentLogExportCreatePayload],
) -> None:
    """Allow labels for up to the combined end-user and account ID limits, and reject larger lists."""
    labels = [
        {"id": str(uuid4()), "source": ConsoleLogIdentitySource.END_USER, "label": f"user-{idx}"}
        for idx in range(MAX_LOG_EXPORT_IDENTITY_LABELS)
    ]
    validated = model_cls.model_validate({"identity_labels": labels})
    assert len(validated.identity_labels) == MAX_LOG_EXPORT_IDENTITY_LABELS

    with pytest.raises(ValidationError):
        model_cls.model_validate(
            {
                "identity_labels": [
                    *labels,
                    {"id": str(uuid4()), "source": ConsoleLogIdentitySource.ACCOUNT, "label": "overflow"},
                ]
            }
        )


@pytest.mark.parametrize(
    ("latest_cls", "status_cls"),
    [
        (ConversationLogExportLatestTaskResponse, ConversationLogExportStatusResponse),
        (WorkflowLogExportLatestTaskResponse, WorkflowLogExportStatusResponse),
        (AgentLogExportLatestTaskResponse, AgentLogExportStatusResponse),
    ],
)
def test_latest_task_response_omits_unpopulated_email_notification_field(
    latest_cls: type[BaseModel], status_cls: type[BaseModel]
) -> None:
    """Keep email_notification only on status responses where the endpoint actually populates it."""
    assert "email_notification" in status_cls.model_fields
    assert "email_notification" in status_cls.model_json_schema()["properties"]
    assert "email_notification" not in latest_cls.model_fields
    assert "email_notification" not in latest_cls.model_json_schema()["properties"]
