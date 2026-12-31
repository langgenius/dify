from unittest.mock import patch

import pytest

from controllers.common.fields import (
    BlockingMetadataResponse,
    ChatPauseReasonResponse,
    Parameters,
    Site,
    WorkflowPauseReasonResponse,
)
from core.app.app_config.common.parameters_mapping import get_parameters_from_feature_dict
from core.workflow.nodes.human_input.pause_reason import serialize_workflow_pause_reason
from graphon.entities.pause_reason import ExternalWait
from models.model import IconType
from services.external_agents.contracts import EXTERNAL_AGENT_WAIT_TYPE
from services.knowledge.entities.citation import RetrievalSourceMetadata


def test_blocking_metadata_preserves_citations_and_drops_unknown_resource_fields() -> None:
    source = RetrievalSourceMetadata(
        position=1,
        retriever_from="api",
        page=2,
        title="Manual",
        doc_metadata={"section": {"tags": ["setup", None]}},
        files=[
            {
                "id": "file-1",
                "name": "diagram.png",
                "extension": "png",
                "mime_type": None,
                "source_url": "https://example.com/diagram.png",
                "size": 256,
            }
        ],
        document_asset_id="asset-1",
        document_revision=3,
        document_version=4,
    )
    resource = source.model_dump(mode="json") | {"id": "resource-1", "message_id": "message-1", "created_at": 123}
    metadata = BlockingMetadataResponse.model_validate(
        {"retriever_resources": [resource | {"internal_only": "private"}]}
    )

    assert metadata.model_dump(mode="json")["retriever_resources"] == [resource]


# spec: service-api-clients/identify-a-paused-execution
@pytest.mark.parametrize("model", [ChatPauseReasonResponse, WorkflowPauseReasonResponse])
def test_blocking_pause_reason_preserves_external_wait_and_drops_unknown_fields(
    model: type[ChatPauseReasonResponse] | type[WorkflowPauseReasonResponse],
) -> None:
    """A serialized external wait keeps its published IDs and excludes undeclared fields."""
    wait = ExternalWait(
        wait_type=EXTERNAL_AGENT_WAIT_TYPE,
        wait_id="invocation",
        node_id="agent",
        node_title="External agent",
        node_execution_id="execution",
        frame_id="root",
    )
    reason = serialize_workflow_pause_reason(wait)
    response = model.model_validate(reason | {"internal_only": "private"})

    assert response.model_dump(mode="json", exclude_unset=True) == reason


def test_parameters_model_round_trip() -> None:
    parameters = get_parameters_from_feature_dict(features_dict={}, user_input_form=[])

    model = Parameters.model_validate(parameters)

    assert model.model_dump(mode="json") == parameters


@pytest.mark.parametrize("enabled", [False, True])
def test_parameters_serializes_show_thoughts(enabled: bool) -> None:
    parameters = get_parameters_from_feature_dict(
        features_dict={"show_thoughts": {"enabled": enabled}}, user_input_form=[]
    )

    assert Parameters.model_validate(parameters).model_dump(mode="json")["show_thoughts"] == {"enabled": enabled}


def test_parameters_defaults_show_thoughts_for_legacy_payload() -> None:
    parameters = dict(get_parameters_from_feature_dict(features_dict={}, user_input_form=[]))
    parameters.pop("show_thoughts")

    assert Parameters.model_validate(parameters).model_dump(mode="json")["show_thoughts"] == {"enabled": False}


def test_site_icon_url_uses_signed_url_for_image_icon() -> None:
    site = Site(
        title="Example",
        chat_color_theme=None,
        chat_color_theme_inverted=False,
        icon_type=IconType.IMAGE,
        icon="file-id",
        icon_background=None,
        description=None,
        copyright=None,
        privacy_policy=None,
        custom_disclaimer=None,
        default_language="en-US",
        show_workflow_steps=True,
        use_icon_as_answer_icon=False,
    )

    with patch("controllers.common.fields.file_helpers.get_signed_file_url", return_value="signed") as mock_helper:
        model = Site.model_validate(site)

        assert model.icon_url == "signed"
        mock_helper.assert_called_once_with("file-id")


def test_site_icon_url_is_none_for_non_image_icon() -> None:
    site = Site(
        title="Example",
        chat_color_theme=None,
        chat_color_theme_inverted=False,
        icon_type=IconType.EMOJI,
        icon="file-id",
        icon_background=None,
        description=None,
        copyright=None,
        privacy_policy=None,
        custom_disclaimer=None,
        default_language="en-US",
        show_workflow_steps=True,
        use_icon_as_answer_icon=False,
    )

    with patch("controllers.common.fields.file_helpers.get_signed_file_url") as mock_helper:
        model = Site.model_validate(site)

        assert model.icon_url is None
        mock_helper.assert_not_called()
