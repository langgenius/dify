from collections.abc import Generator
from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from flask import Flask
from werkzeug.exceptions import NotFound

import controllers.web.saved_message as module
from controllers.common.controller_schemas import SavedMessageCreatePayload, SavedMessageListQuery
from controllers.web.error import NotCompletionAppError
from models.model import App, AppMode, EndUser
from services.errors.message import MessageNotExistsError
from services.saved_message_service import SavedMessageActor, SavedMessagePage
from tests.helpers.unit.model_factories import make_end_user


def _completion_app() -> App:
    return App(id="app-1", tenant_id="tenant-1", mode=AppMode.COMPLETION)


def _chat_app() -> App:
    return App(id="app-1", tenant_id="tenant-1", mode=AppMode.CHAT)


def _end_user() -> EndUser:
    return make_end_user(end_user_id="eu-1")


@pytest.fixture
def saved_messages() -> Generator[MagicMock]:
    service = MagicMock()
    with patch.object(
        module,
        "application_services",
        return_value=SimpleNamespace(saved_messages=service),
    ):
        yield service


_list_get = unwrap(module.SavedMessageListApi.get)
_list_post = unwrap(module.SavedMessageListApi.post)


class TestSavedMessageListApiGet:
    def test_non_completion_mode_raises(self, app: Flask, saved_messages: MagicMock) -> None:
        query = SavedMessageListQuery.model_validate({})
        with app.test_request_context("/saved-messages"), pytest.raises(NotCompletionAppError):
            _list_get(module.SavedMessageListApi(), query, _chat_app(), _end_user())

        saved_messages.pagination_by_last_id.assert_not_called()

    def test_happy_path(self, app: Flask, saved_messages: MagicMock) -> None:
        saved_messages.pagination_by_last_id.return_value = SavedMessagePage(
            limit=20,
            has_more=True,
            data=(),
        )
        query = SavedMessageListQuery.model_validate({"limit": 20})
        app_model = _completion_app()
        end_user = _end_user()

        with app.test_request_context("/saved-messages?limit=20"):
            result = _list_get(module.SavedMessageListApi(), query, app_model, end_user)

        saved_messages.pagination_by_last_id.assert_called_once_with(
            app_id=app_model.id,
            actor=SavedMessageActor.end_user(end_user.id),
            last_id=None,
            limit=20,
        )
        assert result == {"limit": 20, "has_more": True, "data": []}


class TestSavedMessageListApiPost:
    def test_non_completion_mode_raises(self, app: Flask, saved_messages: MagicMock) -> None:
        payload = SavedMessageCreatePayload.model_validate({"message_id": str(uuid4())})
        with app.test_request_context("/saved-messages", method="POST"), pytest.raises(NotCompletionAppError):
            _list_post(module.SavedMessageListApi(), payload, _chat_app(), _end_user())

        saved_messages.save.assert_not_called()

    def test_save_success(self, app: Flask, saved_messages: MagicMock) -> None:
        message_id = str(uuid4())
        payload = SavedMessageCreatePayload.model_validate({"message_id": message_id})
        app_model = _completion_app()
        end_user = _end_user()

        with app.test_request_context("/saved-messages", method="POST"):
            result = _list_post(module.SavedMessageListApi(), payload, app_model, end_user)

        saved_messages.save.assert_called_once_with(
            app_id=app_model.id,
            actor=SavedMessageActor.end_user(end_user.id),
            message_id=message_id,
        )
        assert result == {"result": "success"}

    def test_save_not_found(self, app: Flask, saved_messages: MagicMock) -> None:
        saved_messages.save.side_effect = MessageNotExistsError()
        payload = SavedMessageCreatePayload.model_validate({"message_id": str(uuid4())})

        with (
            app.test_request_context("/saved-messages", method="POST"),
            pytest.raises(NotFound, match="Message Not Exists"),
        ):
            _list_post(module.SavedMessageListApi(), payload, _completion_app(), _end_user())


class TestSavedMessageApi:
    def test_non_completion_mode_raises(self, app: Flask, saved_messages: MagicMock) -> None:
        message_id = uuid4()
        with (
            app.test_request_context(f"/saved-messages/{message_id}", method="DELETE"),
            pytest.raises(NotCompletionAppError),
        ):
            module.SavedMessageApi().delete(_chat_app(), _end_user(), message_id)

        saved_messages.delete.assert_not_called()

    def test_delete_success(self, app: Flask, saved_messages: MagicMock) -> None:
        message_id = uuid4()
        app_model = _completion_app()
        end_user = _end_user()
        with app.test_request_context(f"/saved-messages/{message_id}", method="DELETE"):
            result = module.SavedMessageApi().delete(app_model, end_user, message_id)

        saved_messages.delete.assert_called_once_with(
            app_id=app_model.id,
            actor=SavedMessageActor.end_user(end_user.id),
            message_id=str(message_id),
        )
        assert result == ("", 204)
