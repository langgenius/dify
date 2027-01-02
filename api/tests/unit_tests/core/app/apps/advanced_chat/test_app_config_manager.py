from collections.abc import Callable
from unittest.mock import patch

from core.app.apps.advanced_chat.app_config_manager import AdvancedChatAppConfigManager
from models.model import App, AppMode
from models.workflow import Workflow, WorkflowType
from tests.helpers.unit.model_factories import make_app, make_workflow


def _app() -> App:
    return make_app(name="Advanced Chat App", mode=AppMode.ADVANCED_CHAT, icon_type=None)


def _workflow() -> Workflow:
    return make_workflow(workflow_id="wf-1", workflow_type=WorkflowType.CHAT, graph="{}")


class TestAdvancedChatAppConfigManager:
    def test_get_app_config(self) -> None:
        app_model = _app()
        workflow = _workflow()

        with (
            patch(
                "core.app.apps.advanced_chat.app_config_manager.SensitiveWordAvoidanceConfigManager.convert",
                return_value=None,
            ),
            patch(
                "core.app.apps.advanced_chat.app_config_manager.WorkflowVariablesConfigManager.convert",
                return_value=[],
            ),
        ):
            app_config = AdvancedChatAppConfigManager.get_app_config(app_model, workflow)

        assert (app_config.tenant_id, app_config.app_id) == (app_model.tenant_id, app_model.id)
        assert app_config.workflow_id == "wf-1"
        assert app_config.app_mode == AppMode.ADVANCED_CHAT

    def test_config_validate_filters_keys(self) -> None:
        def _add_key(key: str, value: object) -> Callable[..., tuple[dict[str, object], list[str]]]:
            def _inner(config: dict[str, object], **_: object) -> tuple[dict[str, object], list[str]]:
                return {**config, key: value}, [key]

            return _inner

        with (
            patch(
                "core.app.apps.advanced_chat.app_config_manager.FileUploadConfigManager.validate_and_set_defaults",
                side_effect=_add_key("file_upload", 1),
            ),
            patch(
                "core.app.apps.advanced_chat.app_config_manager.OpeningStatementConfigManager.validate_and_set_defaults",
                side_effect=_add_key("opening_statement", 2),
            ),
            patch(
                "core.app.apps.advanced_chat.app_config_manager.SuggestedQuestionsAfterAnswerConfigManager.validate_and_set_defaults",
                side_effect=_add_key("suggested_questions_after_answer", 3),
            ),
            patch(
                "core.app.apps.advanced_chat.app_config_manager.SpeechToTextConfigManager.validate_and_set_defaults",
                side_effect=_add_key("speech_to_text", 4),
            ),
            patch(
                "core.app.apps.advanced_chat.app_config_manager.TextToSpeechConfigManager.validate_and_set_defaults",
                side_effect=_add_key("text_to_speech", 5),
            ),
            patch(
                "core.app.apps.advanced_chat.app_config_manager.RetrievalResourceConfigManager.validate_and_set_defaults",
                side_effect=_add_key("retriever_resource", 6),
            ),
            patch(
                "core.app.apps.advanced_chat.app_config_manager.SensitiveWordAvoidanceConfigManager.validate_and_set_defaults",
                side_effect=_add_key("sensitive_word_avoidance", 7),
            ),
        ):
            filtered = AdvancedChatAppConfigManager.config_validate(tenant_id="t1", config={"unknown": "dropped"})

        assert filtered == {
            "file_upload": 1,
            "opening_statement": 2,
            "suggested_questions_after_answer": 3,
            "speech_to_text": 4,
            "text_to_speech": 5,
            "retriever_resource": 6,
            "sensitive_word_avoidance": 7,
        }
