"""Unit tests for the validation that Dify adds to the web controllers' request models."""

from __future__ import annotations

from uuid import uuid4

import pytest
from pydantic import ValidationError

from controllers.web.audio import TextToAudioPayload
from controllers.web.completion import ChatMessagePayload
from controllers.web.conversation import ConversationListQuery
from controllers.web.forgot_password import (
    ForgotPasswordCheckPayload,
    ForgotPasswordResetPayload,
    ForgotPasswordSendPayload,
)
from controllers.web.login import EmailCodeLoginVerifyPayload, LoginPayload
from controllers.web.remote_files import RemoteFileUploadPayload


class TestTextToAudioPayload:
    def test_none_message_id_passthrough(self) -> None:
        p = TextToAudioPayload(message_id=None)
        assert p.message_id is None

    def test_invalid_uuid_message_id(self) -> None:
        with pytest.raises(ValidationError, match="not a valid uuid"):
            TextToAudioPayload(message_id="not-a-uuid")


class TestChatMessagePayload:
    def test_valid_uuid_fields(self) -> None:
        cid = str(uuid4())
        pid = str(uuid4())
        p = ChatMessagePayload(inputs={}, query="hi", conversation_id=cid, parent_message_id=pid)
        assert p.conversation_id == cid
        assert p.parent_message_id == pid

    def test_invalid_parent_message_id(self) -> None:
        with pytest.raises(ValidationError, match="not a valid uuid"):
            ChatMessagePayload(inputs={}, query="hi", parent_message_id="bad")


class TestConversationListQuery:
    def test_defaults(self) -> None:
        assert ConversationListQuery().sort_by == "-updated_at"

    def test_limit_lower_bound(self) -> None:
        with pytest.raises(ValidationError):
            ConversationListQuery(limit=0)  # pyrefly: ignore[bad-argument-type]

    def test_limit_upper_bound(self) -> None:
        with pytest.raises(ValidationError):
            ConversationListQuery(limit=101)  # pyrefly: ignore[bad-argument-type]

    def test_limit_boundaries_valid(self) -> None:
        assert ConversationListQuery(limit=1).limit == 1
        assert ConversationListQuery(limit=100).limit == 100

    def test_valid_last_id(self) -> None:
        uid = str(uuid4())
        assert ConversationListQuery(last_id=uid).last_id == uid

    def test_invalid_last_id(self) -> None:
        with pytest.raises(ValidationError, match="not a valid uuid"):
            ConversationListQuery(last_id="not-uuid")


class TestRemoteFileUploadPayload:
    def test_url_syntax_is_validated_by_remote_file_service(self) -> None:
        payload = RemoteFileUploadPayload(url="not-a-url")

        assert payload.url == "not-a-url"


class TestForgotPasswordSendPayload:
    def test_invalid_email(self) -> None:
        with pytest.raises(ValidationError, match="not a valid email"):
            ForgotPasswordSendPayload(email="not-an-email")


class TestForgotPasswordCheckPayload:
    def test_empty_token_rejected(self) -> None:
        with pytest.raises(ValidationError):
            ForgotPasswordCheckPayload(email="a@b.com", code="1234", token="")


class TestForgotPasswordResetPayload:
    def test_weak_password_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Password must contain"):
            ForgotPasswordResetPayload(token="tok", new_password="short", password_confirm="short")


class TestLoginPayload:
    def test_invalid_email(self) -> None:
        with pytest.raises(ValidationError, match="not a valid email"):
            LoginPayload(email="bad", password="Valid1234")

    def test_weak_password(self) -> None:
        with pytest.raises(ValidationError, match="Password must contain"):
            LoginPayload(email="a@b.com", password="weak")


class TestEmailCodeLoginVerifyPayload:
    def test_empty_token_rejected(self) -> None:
        with pytest.raises(ValidationError):
            EmailCodeLoginVerifyPayload(email="a@b.com", code="1234", token="")
