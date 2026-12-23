from __future__ import annotations

import base64
from datetime import datetime
from typing import cast

import pytest

from core.human_input_v2.entities import IMProvider
from core.human_input_v2.im_integration.adapters import CorrelationToken
from core.human_input_v2.im_integration.adapters import feishu_lark as adapter_module
from core.human_input_v2.im_integration.adapters.credentials import FeishuCredentials, LarkCredentials
from core.human_input_v2.im_integration.adapters.feishu_lark import (
    FeishuIMProviderAdapter,
    LarkIMProviderAdapter,
)
from core.human_input_v2.resolved_form import (
    ParagraphInput,
    ResolvedForm,
)


def _credentials() -> FeishuCredentials:
    return FeishuCredentials(
        provider=IMProvider.FEISHU,
        app_id="cli_sanitized_app",
        app_secret="sanitized-app-secret",
        verification_token="sanitized-verification-token",
        encrypt_key="sanitized-encrypt-key",
    )


def test_official_gateway_rejects_an_incomplete_sdk_client(monkeypatch: pytest.MonkeyPatch) -> None:
    client = adapter_module.lark.Client()

    def build_client(_builder: object) -> adapter_module.lark.Client:
        return client

    monkeypatch.setattr(type(adapter_module.lark.Client.builder()), "build", build_client)
    with pytest.raises(RuntimeError, match="required services"):
        adapter_module._OfficialSDKGateway(_credentials(), "https://open.feishu.cn")


def test_webhook_helpers_reject_malformed_boundaries() -> None:
    assert adapter_module._webhook_occurred_at(None) is None
    with pytest.raises(ValueError, match="invalid encrypted"):
        adapter_module._decrypt_webhook_payload(base64.b64encode(b"too-short").decode(), "sanitized-key")
    with pytest.raises(ValueError, match="JSON object"):
        adapter_module._decode_json_object(b"[]")


def test_headerless_resolved_paragraph_renders_without_default() -> None:
    intent = ResolvedForm(
        title="",
        parts=(ParagraphInput(output_variable_name="comment", resolved_default_value=None),),
        actions=(),
        legacy_form_content="This value must not be rendered",
    )
    card = adapter_module._MSFeishuLarkCardCodec().encode(intent, CorrelationToken("opaque-correlation-token"))
    assert "header" not in card
    body = card["body"]
    assert isinstance(body, dict)
    body_elements = body["elements"]
    assert isinstance(body_elements, list)
    form = body_elements[0]
    assert isinstance(form, dict)
    form_elements = form["elements"]
    assert isinstance(form_elements, list)
    paragraph = form_elements[0]
    assert isinstance(paragraph, dict)
    assert "default_value" not in paragraph


def test_wrong_wrapper_credentials_are_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(adapter_module, "_create_sdk_gateway", lambda _credentials, _domain: object())
    feishu = _credentials()
    lark = LarkCredentials(
        provider=IMProvider.LARK,
        app_id=feishu.app_id,
        app_secret=feishu.app_secret,
        verification_token=feishu.verification_token,
        encrypt_key=feishu.encrypt_key,
    )
    with pytest.raises(TypeError, match="Feishu adapter"):
        FeishuIMProviderAdapter(cast(FeishuCredentials, lark))
    with pytest.raises(TypeError, match="Lark adapter"):
        LarkIMProviderAdapter(cast(LarkCredentials, feishu))
