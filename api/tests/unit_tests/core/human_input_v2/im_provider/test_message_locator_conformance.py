from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from core.human_input_v2.entities import IMProvider
from core.human_input_v2.im_integration.adapters import MessageLocator
from core.human_input_v2.im_integration.adapters import dingtalk as dingtalk_module
from core.human_input_v2.im_integration.adapters import feishu_lark as feishu_lark_module
from core.human_input_v2.im_integration.adapters import ms_teams as ms_teams_module
from core.human_input_v2.im_integration.adapters import slack as slack_module
from core.human_input_v2.im_integration.adapters import wecom as wecom_module
from core.human_input_v2.im_integration.adapters.message_locator import _Base64JSONLocatorPayload

_URLSAFE_BASE64_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
_ASCII_TEXT = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_:/.@"


@dataclass(frozen=True, slots=True)
class _PayloadCase:
    payload_cls: type[
        slack_module._SlackLocatorPayload
        | feishu_lark_module._FeishuLarkLocatorPayload
        | ms_teams_module._MSTeamsLocatorPayload
        | dingtalk_module._DingTalkLocatorPayload
        | wecom_module._WeComLocatorPayload
    ]
    example: dict[str, object]
    valid_providers: tuple[IMProvider, ...]
    expected_fields: frozenset[str]


def _payload_cases() -> tuple[_PayloadCase, ...]:
    return (
        _PayloadCase(
            payload_cls=slack_module._SlackLocatorPayload,
            example={
                "v": 1,
                "p": IMProvider.SLACK,
                "channel_id": "D0123456789",
                "message_ts": "1712345678.123456",
            },
            valid_providers=(IMProvider.SLACK,),
            expected_fields=frozenset({"v", "p", "channel_id", "message_ts"}),
        ),
        _PayloadCase(
            payload_cls=feishu_lark_module._FeishuLarkLocatorPayload,
            example={
                "v": 1,
                "p": IMProvider.FEISHU,
                "message_id": "om_sanitized_card",
            },
            valid_providers=(IMProvider.FEISHU, IMProvider.LARK),
            expected_fields=frozenset({"v", "p", "message_id"}),
        ),
        _PayloadCase(
            payload_cls=dingtalk_module._DingTalkLocatorPayload,
            example={
                "v": 1,
                "p": IMProvider.DING_TALK,
                "process_query_key": "sanitized-process-key",
            },
            valid_providers=(IMProvider.DING_TALK,),
            expected_fields=frozenset({"v", "p", "process_query_key"}),
        ),
        _PayloadCase(
            payload_cls=wecom_module._WeComLocatorPayload,
            example={
                "v": 1,
                "p": IMProvider.WE_COM,
                "message_id": "fake-message-id-001",
            },
            valid_providers=(IMProvider.WE_COM,),
            expected_fields=frozenset({"v", "p", "message_id"}),
        ),
        _PayloadCase(
            payload_cls=ms_teams_module._MSTeamsLocatorPayload,
            example={
                "v": 1,
                "p": IMProvider.MS_TEAMS,
                "service_url": "https://smba.trafficmanager.net/teams/",
                "conversation_id": "sanitized-conversation",
                "activity_id": "sanitized-activity",
            },
            valid_providers=(IMProvider.MS_TEAMS,),
            expected_fields=frozenset({"v", "p", "service_url", "conversation_id", "activity_id"}),
        ),
    )


def _json_text_round_trip(locator: MessageLocator) -> MessageLocator:
    stored = json.dumps({"locator": str(locator)}, separators=(",", ":"))
    recovered = json.loads(stored)["locator"]
    assert isinstance(recovered, str)
    return MessageLocator(recovered)


def _make_invalid_json_locator(payload: bytes) -> str:
    return base64.urlsafe_b64encode(payload).rstrip(b"=").decode("ascii")


def _non_blank_text(*, max_size: int = 24) -> st.SearchStrategy[str]:
    return st.text(alphabet=_ASCII_TEXT, min_size=1, max_size=max_size)


@pytest.mark.parametrize("case", _payload_cases(), ids=lambda case: case.payload_cls.__name__)
def test_locator_payload_rejects_blank_fields_unknown_version_and_foreign_provider(case: _PayloadCase) -> None:
    payload_cls = case.payload_cls
    blank_field = next(field_name for field_name in case.example if field_name not in {"v", "p"})
    with pytest.raises(ValidationError):
        payload_cls.model_validate({**case.example, blank_field: " "})
    with pytest.raises(ValidationError):
        payload_cls.model_validate({**case.example, "v": 2})

    for valid_provider in case.valid_providers:
        validated = payload_cls.model_validate({**case.example, "p": valid_provider})
        assert validated.p is valid_provider

    wrong_provider = next(provider for provider in IMProvider if provider not in case.valid_providers)
    with pytest.raises(ValidationError):
        payload_cls.model_validate({**case.example, "p": wrong_provider})


@pytest.mark.parametrize("case", _payload_cases(), ids=lambda case: case.payload_cls.__name__)
def test_locator_json_shape_is_exact_and_round_trips_through_public_scalar_boundary(case: _PayloadCase) -> None:
    payload = case.payload_cls.model_validate(case.example)
    encoded = payload.encode()
    recovered_locator = _json_text_round_trip(MessageLocator(encoded))
    decoded_payload = case.payload_cls.decode(str(recovered_locator))
    serialized_payload = base64.urlsafe_b64decode(str(recovered_locator) + ("=" * (-len(str(recovered_locator)) % 4)))
    decoded_json = json.loads(serialized_payload)

    assert decoded_payload == payload
    assert isinstance(decoded_json, dict)
    assert set(decoded_json) == case.expected_fields
    assert decoded_json["v"] == 1
    expected_provider = case.example["p"]
    assert isinstance(expected_provider, IMProvider)
    assert decoded_json["p"] == expected_provider.value


@pytest.mark.parametrize("case", _payload_cases(), ids=lambda case: case.payload_cls.__name__)
def test_locator_reads_additive_fields_without_rewriting_the_opaque_value(case: _PayloadCase) -> None:
    serialized = json.dumps(
        {**case.example, "future_optional": None, "future_extension": {"nested": {"optional": None}}}
    ).encode()
    locator = MessageLocator(base64.urlsafe_b64encode(serialized).decode().rstrip("="))
    stored = _json_text_round_trip(locator)

    assert case.payload_cls.decode(stored) == case.payload_cls.model_validate(case.example)
    assert stored == locator


@pytest.mark.parametrize(
    ("payload_cls", "invalid_locator"),
    [
        pytest.param(slack_module._SlackLocatorPayload, "invalid.", id="slack-invalid-alphabet"),
        pytest.param(slack_module._SlackLocatorPayload, "AA=", id="slack-malformed-padding"),
        pytest.param(slack_module._SlackLocatorPayload, "A", id="slack-invalid-length"),
        pytest.param(
            slack_module._SlackLocatorPayload,
            _make_invalid_json_locator(b"{"),
            id="slack-malformed-json",
        ),
        pytest.param(
            slack_module._SlackLocatorPayload,
            _make_invalid_json_locator(b'{"v":1,"p":"slack"}'),
            id="slack-incomplete-json",
        ),
    ],
)
def test_locator_decoder_rejects_invalid_public_scalar_forms(
    payload_cls: type[_Base64JSONLocatorPayload],
    invalid_locator: str,
) -> None:
    with pytest.raises((ValidationError, ValueError)):
        payload_cls.decode(invalid_locator)


@settings(max_examples=40)
@given(
    channel_id=_non_blank_text(),
    message_ts=st.tuples(
        st.integers(min_value=0, max_value=10**12),
        st.integers(min_value=0, max_value=999999),
    ).map(lambda parts: f"{parts[0]}.{parts[1]:06d}"),
)
def test_slack_locator_payload_obeys_the_codec_law(channel_id: str, message_ts: str) -> None:
    payload = slack_module._SlackLocatorPayload(
        v=1,
        p=IMProvider.SLACK,
        channel_id=channel_id,
        message_ts=message_ts,
    )
    encoded = payload.encode()

    assert _URLSAFE_BASE64_PATTERN.fullmatch(encoded) is not None
    assert slack_module._SlackLocatorPayload.decode(encoded) == payload
