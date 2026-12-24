from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest
from pydantic import JsonValue

from core.human_input import ButtonStyle
from core.human_input_v2.entities import IMProvider
from core.human_input_v2.im_integration.adapters import (
    AuthenticatedIMEvent,
    CardAssessment,
    CorrelationToken,
    DynamicCardMessagingError,
    IMCardEvent,
    IMEventIngressKind,
    ProviderUserId,
    UnrecognizedIMEvent,
    ms_teams,
)
from core.human_input_v2.resolved_form import MarkdownFragment, ParagraphInput, ResolvedForm, SelectInput, UserAction

_CALLBACK_FIXTURE_PATH = Path(__file__).parent / "fixtures" / "ms_teams_card_submit.json"
_RECEIVED_AT = datetime(2026, 8, 12, 2, 26, 40)
_MISSING_CALLBACK_VALUE = object()


def _form(*, first_input_name: str = "comment-🧪") -> ResolvedForm:
    return ResolvedForm(
        title="Approval request",
        parts=(
            MarkdownFragment(text="Review the generated answer."),
            ParagraphInput(output_variable_name=first_input_name, resolved_default_value="Looks good"),
            SelectInput(output_variable_name="decision", options=("ship", "hold"), resolved_default_value="hold"),
        ),
        actions=(
            UserAction(id="approve-✅", title="Approve", button_style=ButtonStyle.PRIMARY),
            UserAction(id="reject", title="Reject", button_style=ButtonStyle.ACCENT),
        ),
        legacy_form_content="This value must not be rendered",
    )


def _callback_fixture() -> dict[str, object]:
    callback = json.loads(_CALLBACK_FIXTURE_PATH.read_text())
    assert isinstance(callback, dict)
    return callback


def _event(
    callback: dict[str, object] | None = None,
    *,
    provider: IMProvider = IMProvider.MS_TEAMS,
    event_type: str | None = "message",
    payload: str | None = None,
) -> AuthenticatedIMEvent:
    serialized_payload = payload
    if serialized_payload is None:
        serialized_payload = json.dumps(callback or _callback_fixture(), ensure_ascii=False, separators=(",", ":"))
    return AuthenticatedIMEvent(
        provider=provider,
        provider_tenant_id="test-only-tenant",
        event_id="test-only-card-event",
        event_type=event_type,
        occurred_at=None,
        received_at=_RECEIVED_AT,
        ingress_kind=IMEventIngressKind.WEBHOOK,
        payload=serialized_payload,
    )


def test_class_level_codec_encodes_the_complete_collision_safe_adaptive_card() -> None:
    decoder = ms_teams.MSTeamsIMProviderAdapter.card_event_decoder()

    assert isinstance(decoder, ms_teams._MSTeamsCardCodec)
    assert decoder.assess(_form()) == CardAssessment(representable=True)
    assert decoder.encode(_form(), CorrelationToken("correlation-🔐")) == {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "type": "AdaptiveCard",
        "version": "1.5",
        "body": [
            {
                "type": "TextBlock",
                "text": "Approval request",
                "wrap": True,
                "size": "Medium",
                "weight": "Bolder",
            },
            {
                "type": "TextBlock",
                "text": "Review the generated answer.",
                "wrap": True,
            },
            {
                "type": "Input.Text",
                "id": "comment-🧪",
                "label": "comment-🧪",
                "isMultiline": True,
                "value": "Looks good",
            },
            {
                "type": "Input.ChoiceSet",
                "id": "decision",
                "label": "decision",
                "choices": [
                    {"title": "ship", "value": "ship"},
                    {"title": "hold", "value": "hold"},
                ],
                "style": "compact",
                "value": "hold",
            },
        ],
        "actions": [
            {
                "type": "Action.Submit",
                "title": "Approve",
                "data": {
                    "__dify.human_input": {
                        "version": 1,
                        "action_id": "approve-✅",
                        "correlation_token": "correlation-🔐",
                    }
                },
            },
            {
                "type": "Action.Submit",
                "title": "Reject",
                "data": {
                    "__dify.human_input": {
                        "version": 1,
                        "action_id": "reject",
                        "correlation_token": "correlation-🔐",
                    }
                },
            },
        ],
    }


def test_codec_rejects_the_reserved_metadata_member_before_provider_io() -> None:
    codec = ms_teams._MSTeamsCardCodec()
    colliding_form = _form(first_input_name="__dify.human_input")

    assessment = codec.assess(colliding_form)

    assert assessment.representable is False
    assert assessment.reason == "Microsoft Teams card input identifier is reserved."
    with pytest.raises(DynamicCardMessagingError) as raised:
        codec.encode(colliding_form, CorrelationToken("correlation"))
    assert str(raised.value) == assessment.reason


@pytest.mark.parametrize("activity_type", ["message", "invoke"])
def test_sanitized_submit_fixture_decodes_exact_unicode_round_trip(activity_type: str) -> None:
    callback = _callback_fixture()
    callback["type"] = activity_type

    result = ms_teams.MSTeamsIMProviderAdapter.card_event_decoder().decode(_event(callback, event_type=activity_type))

    assert result == IMCardEvent(
        provider_user_id=ProviderUserId("11111111-2222-4333-8444-abcdefabcdef"),
        action_id="approve-✅",
        inputs={"comment-🧪": "Ready 🚀", "decision": "ship"},
        correlation_token=CorrelationToken("correlation-🔐"),
    )
    assert isinstance(result, IMCardEvent)
    assert "__dify.human_input" not in result.inputs


@pytest.mark.parametrize("activity_type", ["message", "invoke"])
def test_card_actor_uses_the_directory_object_id(activity_type: str) -> None:
    callback = _callback_fixture()
    callback["type"] = activity_type
    callback["from"] = {
        "id": "29:test-only-bot-framework-user",
        "aadObjectId": "11111111-2222-4333-8444-ABCDEFABCDEF",
    }

    result = ms_teams.MSTeamsIMProviderAdapter.card_event_decoder().decode(_event(callback, event_type=activity_type))

    assert isinstance(result, IMCardEvent)
    assert result.provider_user_id == ProviderUserId("11111111-2222-4333-8444-abcdefabcdef")


@pytest.mark.parametrize("aad_object_id", [..., None, "", " ", "invalid-guid", "29:teams-user", True, 7, [], {}])
def test_card_actor_requires_a_valid_directory_object_id(aad_object_id: object) -> None:
    callback = _callback_fixture()
    actor: dict[str, object] = {"id": "29:test-only-bot-framework-user"}
    if aad_object_id is not ...:
        actor["aadObjectId"] = aad_object_id
    callback["from"] = actor

    with pytest.raises(
        ms_teams.IMCardEventDecodingError, match=r"^Microsoft Teams card event schema is invalid\.$"
    ) as raised:
        ms_teams.MSTeamsIMProviderAdapter.card_event_decoder().decode(_event(callback))

    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None


@pytest.mark.parametrize(
    "event",
    [
        _event(provider=IMProvider.SLACK, payload="not-json"),
        _event(event_type="conversationUpdate", payload="not-json"),
        _event(
            {
                "type": "message",
                "from": {"id": "foreign-user"},
                "value": {"foreign": "interaction"},
            }
        ),
        _event(
            {
                "type": "invoke",
                "from": {"id": "foreign-user"},
                "value": {"__dify.human_input.legacy": {"action_id": "legacy"}},
            },
            event_type="invoke",
        ),
    ],
    ids=("foreign-provider", "non-card-type", "foreign-message", "near-marker"),
)
def test_non_applicable_or_foreign_events_are_unrecognized(event: AuthenticatedIMEvent) -> None:
    result = ms_teams.MSTeamsIMProviderAdapter.card_event_decoder().decode(event)

    assert isinstance(result, UnrecognizedIMEvent)


@pytest.mark.parametrize(
    "payload",
    [
        "not-json",
        "[]",
        '{"type":"message","value":{"__dify.human_input":NaN}}',
        '{"type":"message","value":{"__dify.human_input":{},"unsafe":1e400}}',
    ],
    ids=("invalid-json", "non-object-root", "non-standard-constant", "overflowing-input-number"),
)
def test_transport_discriminated_invalid_json_fails_safely(payload: str) -> None:
    with pytest.raises(ms_teams.IMCardEventDecodingError) as raised:
        ms_teams.MSTeamsIMProviderAdapter.card_event_decoder().decode(_event(payload=payload))

    assert str(raised.value) in {
        "Microsoft Teams card event payload is invalid.",
        "Microsoft Teams card event schema is invalid.",
    }


@pytest.mark.parametrize("activity_type", ["message", "invoke"])
@pytest.mark.parametrize(
    "foreign_value",
    [_MISSING_CALLBACK_VALUE, None, "value", [], True, 1],
    ids=("missing", "null", "string", "array", "boolean", "integer"),
)
def test_applicable_callback_without_object_marker_is_unrecognized(
    activity_type: str,
    foreign_value: object,
) -> None:
    callback = _callback_fixture()
    callback["type"] = activity_type
    if foreign_value is _MISSING_CALLBACK_VALUE:
        callback.pop("value")
    else:
        callback["value"] = foreign_value

    result = ms_teams.MSTeamsIMProviderAdapter.card_event_decoder().decode(_event(callback, event_type=activity_type))

    assert isinstance(result, UnrecognizedIMEvent)


def test_recognized_callback_rejects_internal_actor_field_name() -> None:
    callback = _callback_fixture()
    callback.pop("from")
    callback["actor"] = {"id": "fabricated-user", "aadObjectId": "11111111-2222-4333-8444-abcdefabcdef"}

    with pytest.raises(
        ms_teams.IMCardEventDecodingError,
        match=r"^Microsoft Teams card event schema is invalid\.$",
    ) as raised:
        ms_teams.MSTeamsIMProviderAdapter.card_event_decoder().decode(_event(callback))

    assert "fabricated-user" not in repr(raised.value)
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None


@pytest.mark.parametrize("invalid_actor", [None, "actor", {}])
def test_recognized_callback_rejects_missing_or_invalid_actor(invalid_actor: object) -> None:
    callback = _callback_fixture()
    if invalid_actor is None:
        callback.pop("from")
    else:
        callback["from"] = invalid_actor

    with pytest.raises(
        ms_teams.IMCardEventDecodingError,
        match=r"^Microsoft Teams card event schema is invalid\.$",
    ):
        ms_teams.MSTeamsIMProviderAdapter.card_event_decoder().decode(_event(callback))


@pytest.mark.parametrize(
    "invalid_metadata",
    [
        None,
        "metadata",
        [],
        {},
        {"version": 2, "action_id": "approve", "correlation_token": "correlation"},
        {"version": 1, "correlation_token": "correlation"},
        {"version": 1, "action_id": "", "correlation_token": "correlation"},
        {"version": 1, "action_id": True, "correlation_token": "correlation"},
        {"version": 1, "action_id": "approve"},
        {"version": 1, "action_id": "approve", "correlation_token": None},
        {"version": 1, "action_id": "approve", "correlation_token": 7},
    ],
    ids=(
        "null",
        "string",
        "array",
        "missing-members",
        "version",
        "missing-action",
        "empty-action",
        "typed-action",
        "missing-token",
        "null-token",
        "typed-token",
    ),
)
def test_recognized_callback_rejects_invalid_metadata(invalid_metadata: object) -> None:
    callback = _callback_fixture()
    callback_value = callback["value"]
    assert isinstance(callback_value, dict)
    callback_value["__dify.human_input"] = invalid_metadata

    with pytest.raises(
        ms_teams.IMCardEventDecodingError,
        match=r"^Microsoft Teams card event schema is invalid\.$",
    ):
        ms_teams.MSTeamsIMProviderAdapter.card_event_decoder().decode(_event(callback))


def test_callback_reads_additive_metadata_without_changing_the_event() -> None:
    callback = _callback_fixture()
    decoder = ms_teams.MSTeamsIMProviderAdapter.card_event_decoder()
    expected = decoder.decode(_event(callback))
    value = callback["value"]
    assert isinstance(value, dict)
    metadata = value["__dify.human_input"]
    assert isinstance(metadata, dict)
    metadata["future_optional"] = None
    extension: JsonValue = {"nested": {"optional": None}}
    metadata["future_extension"] = extension
    event = _event(callback)
    original = event.payload
    assert decoder.decode(event) == expected
    assert event.payload == original


def test_decoding_error_does_not_retain_callback_secrets_or_validation_exceptions() -> None:
    callback = _callback_fixture()
    callback["from"] = {
        "id": "secret-actor",
        "aadObjectId": "11111111-2222-4333-8444-abcdefabcdef",
        "name": "secret-profile",
    }
    callback_value = callback["value"]
    assert isinstance(callback_value, dict)
    callback_value["__dify.human_input"] = {
        "version": 1,
        "action_id": 7,
        "correlation_token": "secret-correlation-token",
    }
    callback_value["secret-input-name"] = "secret-submitted-value"

    with pytest.raises(ms_teams.IMCardEventDecodingError) as raised:
        ms_teams.MSTeamsIMProviderAdapter.card_event_decoder().decode(_event(callback))

    diagnostic = " ".join((str(raised.value), repr(raised.value), repr(raised.value.args)))
    for sensitive_value in (
        "secret-actor",
        "secret-profile",
        "secret-correlation-token",
        "secret-input-name",
        "secret-submitted-value",
    ):
        assert sensitive_value not in diagnostic
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None
