from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path

import pytest
from pydantic import JsonValue, TypeAdapter

from core.human_input import ButtonStyle
from core.human_input_v2.entities import IMProvider
from core.human_input_v2.im_integration.adapters import (
    AuthenticatedIMEvent,
    CorrelationToken,
    IMCardEvent,
    IMCardEventDecodingError,
    IMEventIngressKind,
    ProviderUserId,
    UnrecognizedIMEvent,
)
from core.human_input_v2.im_integration.adapters.slack import SlackIMProviderAdapter, _SlackCardCodec
from core.human_input_v2.resolved_form import MarkdownFragment, ParagraphInput, ResolvedForm, SelectInput, UserAction

_FIXTURE_DIRECTORY = Path(__file__).with_name("fixtures")
_WEBHOOK_FIXTURE = _FIXTURE_DIRECTORY / "slack_block_actions_webhook.json"
_SOCKET_MODE_FIXTURE = _FIXTURE_DIRECTORY / "slack_block_actions_socket_mode.json"
_LIVE_CAPTURE_SOCKET_MODE_FIXTURE = _FIXTURE_DIRECTORY / "slack_block_actions_live_capture_socket_mode.json"
_STATIC_SELECT_INTERACTION_FIXTURE = _FIXTURE_DIRECTORY / "slack_block_actions_static_select_socket_mode.json"
_RADIO_BUTTONS_INTERACTION_FIXTURE = _FIXTURE_DIRECTORY / "slack_block_actions_radio_buttons_webhook.json"
_RECEIVED_AT = datetime(2026, 8, 11, 12, 0, 0)


def _fixture(path: Path) -> dict[str, object]:
    decoded = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(decoded, dict)
    return decoded


def _event(
    callback: dict[str, object],
    *,
    provider: IMProvider = IMProvider.SLACK,
    event_type: str = "block_actions",
    ingress_kind: IMEventIngressKind = IMEventIngressKind.WEBHOOK,
) -> AuthenticatedIMEvent:
    return AuthenticatedIMEvent(
        provider=provider,
        provider_tenant_id="T012SANITIZED",
        event_id=None,
        event_type=event_type,
        occurred_at=None,
        received_at=_RECEIVED_AT,
        ingress_kind=ingress_kind,
        payload=json.dumps(callback, ensure_ascii=False, sort_keys=True),
    )


def _form() -> ResolvedForm:
    return ResolvedForm(
        title="Approval",
        parts=(
            MarkdownFragment(text="Review the response."),
            ParagraphInput(output_variable_name="说明📝", resolved_default_value="初始值"),
            SelectInput(output_variable_name="选择🌐", options=("选项 α", "选项 β"), resolved_default_value="选项 β"),
        ),
        actions=(UserAction(id="批准✅", title="Approve", button_style=ButtonStyle.PRIMARY),),
        legacy_form_content="unused",
    )


def _message_blocks(callback: dict[str, object]) -> list[dict[str, object]]:
    message = callback["message"]
    assert isinstance(message, dict)
    blocks = message["blocks"]
    assert isinstance(blocks, list)
    assert all(isinstance(block, dict) for block in blocks)
    return blocks


def _input_blocks(callback: dict[str, object]) -> list[dict[str, object]]:
    return [block for block in _message_blocks(callback) if block.get("type") == "input"]


def _encoded_blocks(encoded: Mapping[str, JsonValue]) -> list[dict[str, JsonValue]]:
    return TypeAdapter(list[dict[str, JsonValue]]).validate_python(encoded["blocks"], strict=True)


def _json_object(value: JsonValue) -> dict[str, JsonValue]:
    assert isinstance(value, dict)
    return value


def _state_values(callback: dict[str, object]) -> dict[str, object]:
    state = callback["state"]
    assert isinstance(state, dict)
    values = state["values"]
    assert isinstance(values, dict)
    return values


def _event_with_raw_json_extra(raw_json_value: str) -> AuthenticatedIMEvent:
    callback = _fixture(_WEBHOOK_FIXTURE)
    serialized_callback = json.dumps(callback, ensure_ascii=False, sort_keys=True)
    assert serialized_callback.endswith("}")
    return AuthenticatedIMEvent(
        provider=IMProvider.SLACK,
        provider_tenant_id="T012SANITIZED",
        event_id=None,
        event_type="block_actions",
        occurred_at=None,
        received_at=_RECEIVED_AT,
        ingress_kind=IMEventIngressKind.WEBHOOK,
        payload=f'{serialized_callback[:-1]},"ignored_extra":{raw_json_value}}}',
    )


def test_sender_renders_dify_namespaced_form_structure() -> None:
    codec = _SlackCardCodec()
    encoded = codec.encode(_form(), CorrelationToken("关联令牌-🌍"))
    repeated = codec.encode(_form(), CorrelationToken("关联令牌-🌍"))

    assert set(encoded) == {"blocks"}
    blocks = _encoded_blocks(encoded)
    input_blocks = [block for block in blocks if block["type"] == "input"]
    assert len(input_blocks) == 2
    assert [block["block_id"] for block in input_blocks] == ["__dify.input.0", "__dify.input.1"]
    assert [_json_object(block["element"])["action_id"] for block in input_blocks] == ["说明📝", "选择🌐"]
    assert input_blocks[0]["element"] == {
        "action_id": "说明📝",
        "type": "plain_text_input",
        "multiline": True,
        "initial_value": "初始值",
    }
    assert input_blocks[1]["element"] == {
        "action_id": "选择🌐",
        "type": "static_select",
        "placeholder": {"type": "plain_text", "text": "Select an option"},
        "options": [
            {"text": {"type": "plain_text", "text": "选项 α"}, "value": "选项 α"},
            {"text": {"type": "plain_text", "text": "选项 β"}, "value": "选项 β"},
        ],
        "initial_option": {"text": {"type": "plain_text", "text": "选项 β"}, "value": "选项 β"},
    }

    actions_block = next(block for block in blocks if block["type"] == "actions")
    assert actions_block["block_id"] == "__dify.actions"
    elements = actions_block["elements"]
    assert isinstance(elements, list)
    action = _json_object(elements[0])
    assert action["action_id"] == "批准✅"
    serialized_metadata = action["value"]
    assert isinstance(serialized_metadata, str)
    assert json.loads(serialized_metadata) == {
        "version": 1,
        "action_id": "批准✅",
        "correlation_token": "关联令牌-🌍",
    }
    assert repeated == encoded


def test_webhook_and_socket_mode_callbacks_converge_with_exact_unicode_round_trip() -> None:
    decoder = SlackIMProviderAdapter.card_event_decoder()

    webhook_result = decoder.decode(_event(_fixture(_WEBHOOK_FIXTURE)))
    socket_result = decoder.decode(_event(_fixture(_SOCKET_MODE_FIXTURE), ingress_kind=IMEventIngressKind.STREAM))

    expected = IMCardEvent(
        provider_user_id=ProviderUserId("U012SANITIZED"),
        action_id="批准✅",
        inputs={"说明📝": "你好，世界 🌍", "选择🌐": "选项 β"},
        correlation_token=CorrelationToken("关联令牌-🌍"),
    )
    assert webhook_result == expected
    assert socket_result == expected


@pytest.mark.timeout(60)
def test_decoder_remains_usable_after_garbage_collection() -> None:
    # A fresh process prevents earlier callbacks from resolving the lazy model annotations before GC.
    script = """
import gc
import sys
from datetime import datetime
from pathlib import Path

from core.human_input_v2.entities import IMProvider
from core.human_input_v2.im_integration.adapters import (
    AuthenticatedIMEvent, CorrelationToken, IMCardEvent, IMEventIngressKind, ProviderUserId,
)
from core.human_input_v2.im_integration.adapters.slack import SlackIMProviderAdapter

gc.collect()
event = AuthenticatedIMEvent(
    provider=IMProvider.SLACK,
    provider_tenant_id="T012SANITIZED",
    event_id=None,
    event_type="block_actions",
    occurred_at=None,
    received_at=datetime(2026, 8, 11, 12),
    ingress_kind=IMEventIngressKind.WEBHOOK,
    payload=Path(sys.argv[1]).read_text(encoding="utf-8"),
)
assert SlackIMProviderAdapter.card_event_decoder().decode(event) == IMCardEvent(
    provider_user_id=ProviderUserId("U012SANITIZED"),
    action_id="批准✅",
    inputs={"说明📝": "你好，世界 🌍", "选择🌐": "选项 β"},
    correlation_token=CorrelationToken("关联令牌-🌍"),
)
"""
    api_root = Path(__file__).resolve().parents[5]
    completed = subprocess.run(
        [sys.executable, "-c", script, str(_WEBHOOK_FIXTURE)],
        cwd=api_root,
        env={**os.environ, "PYTHONPATH": str(api_root)},
        capture_output=True,
        text=True,
        timeout=45,
        check=False,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr


@pytest.mark.parametrize(
    ("fixture_path", "declared_ingress_kind"),
    [
        pytest.param(_SOCKET_MODE_FIXTURE, IMEventIngressKind.WEBHOOK, id="socket-envelope-as-webhook"),
        pytest.param(_WEBHOOK_FIXTURE, IMEventIngressKind.STREAM, id="webhook-root-as-stream"),
    ],
)
def test_decoder_rejects_declared_ingress_payload_mismatch(
    fixture_path: Path,
    declared_ingress_kind: IMEventIngressKind,
) -> None:
    event = _event(_fixture(fixture_path), ingress_kind=declared_ingress_kind)

    with pytest.raises(IMCardEventDecodingError):
        SlackIMProviderAdapter.card_event_decoder().decode(event)


def test_real_socket_mode_callback_capture_decodes_with_exact_unicode_round_trip() -> None:
    assert _LIVE_CAPTURE_SOCKET_MODE_FIXTURE.exists()

    decoded = _SlackCardCodec().decode(
        _event(_fixture(_LIVE_CAPTURE_SOCKET_MODE_FIXTURE), ingress_kind=IMEventIngressKind.STREAM)
    )

    assert decoded == IMCardEvent(
        provider_user_id=ProviderUserId("U012SANITIZED"),
        action_id="批准✅",
        inputs={"说明📝": "你好，世界 🌍", "选择🌐": "选项 β"},
        correlation_token=CorrelationToken("关联令牌-🌍"),
    )


@pytest.mark.parametrize(
    ("fixture_path", "ingress_kind"),
    [
        pytest.param(_STATIC_SELECT_INTERACTION_FIXTURE, IMEventIngressKind.STREAM, id="static-select"),
        pytest.param(_RADIO_BUTTONS_INTERACTION_FIXTURE, IMEventIngressKind.WEBHOOK, id="radio-buttons"),
    ],
)
def test_selection_change_block_actions_are_unrecognized(
    fixture_path: Path,
    ingress_kind: IMEventIngressKind,
) -> None:
    result = SlackIMProviderAdapter.card_event_decoder().decode(
        _event(_fixture(fixture_path), ingress_kind=ingress_kind)
    )

    assert isinstance(result, UnrecognizedIMEvent)


@pytest.mark.parametrize(
    "callback",
    [
        pytest.param({"type": "block_actions"}, id="missing-actions"),
        pytest.param({"type": "block_actions", "actions": []}, id="empty-actions"),
        pytest.param(
            {"type": "block_actions", "actions": [None, 42, "foreign-action", {}]},
            id="non-object-actions-without-dify-marker",
        ),
        pytest.param(
            {"type": "block_actions", "actions": [{"block_id": "__dify.actions.legacy"}]},
            id="near-dify-action-block-id",
        ),
    ],
)
def test_block_actions_without_any_dify_submission_marker_are_unrecognized(
    callback: dict[str, object],
) -> None:
    result = SlackIMProviderAdapter.card_event_decoder().decode(_event(callback))

    assert isinstance(result, UnrecognizedIMEvent)


@pytest.mark.parametrize(
    ("action_type", "action_value"),
    [
        pytest.param("static_select", None, id="wrong-action-type-without-value"),
        pytest.param("button", {"unexpected": "object"}, id="wrong-action-value-type"),
    ],
)
def test_dify_submission_marker_enables_strict_action_validation(
    action_type: str,
    action_value: object,
) -> None:
    callback = _fixture(_WEBHOOK_FIXTURE)
    actions = callback["actions"]
    assert isinstance(actions, list)
    action = actions[0]
    assert isinstance(action, dict)
    action["type"] = action_type
    if action_value is None:
        action.pop("value")
    else:
        action["value"] = action_value

    with pytest.raises(IMCardEventDecodingError):
        SlackIMProviderAdapter.card_event_decoder().decode(_event(callback))


def test_zero_input_callback_may_omit_state() -> None:
    callback = _fixture(_WEBHOOK_FIXTURE)
    message_blocks = _message_blocks(callback)
    message_blocks[:] = [block for block in message_blocks if block.get("type") != "input"]
    callback.pop("state")

    decoded = SlackIMProviderAdapter.card_event_decoder().decode(_event(callback))

    assert decoded == IMCardEvent(
        provider_user_id=ProviderUserId("U012SANITIZED"),
        action_id="批准✅",
        inputs={},
        correlation_token=CorrelationToken("关联令牌-🌍"),
    )


def test_zero_input_callback_may_have_empty_state() -> None:
    callback = _fixture(_WEBHOOK_FIXTURE)
    message_blocks = _message_blocks(callback)
    message_blocks[:] = [block for block in message_blocks if block.get("type") != "input"]
    callback["state"] = {"values": dict[str, object]()}

    decoded = SlackIMProviderAdapter.card_event_decoder().decode(_event(callback))

    assert isinstance(decoded, IMCardEvent)
    assert decoded.inputs == {}


def test_decoder_rejects_state_missing_one_expected_input() -> None:
    callback = _fixture(_WEBHOOK_FIXTURE)
    _state_values(callback).pop("__dify.input.1")

    with pytest.raises(IMCardEventDecodingError):
        SlackIMProviderAdapter.card_event_decoder().decode(_event(callback))


def test_decoder_rejects_non_input_message_block_claiming_reserved_input_id() -> None:
    callback = _fixture(_WEBHOOK_FIXTURE)
    input_block = _input_blocks(callback)[1]
    input_block["type"] = "section"
    _state_values(callback).pop("__dify.input.1")

    with pytest.raises(IMCardEventDecodingError):
        SlackIMProviderAdapter.card_event_decoder().decode(_event(callback))


def test_decoder_rejects_non_actions_message_block_claiming_reserved_actions_id() -> None:
    callback = _fixture(_WEBHOOK_FIXTURE)
    actions_block = next(block for block in _message_blocks(callback) if block.get("type") == "actions")
    actions_block["type"] = "section"

    with pytest.raises(IMCardEventDecodingError):
        SlackIMProviderAdapter.card_event_decoder().decode(_event(callback))


def test_decoder_rejects_message_without_sender_owned_actions_block() -> None:
    callback = _fixture(_WEBHOOK_FIXTURE)
    message_blocks = _message_blocks(callback)
    message_blocks[:] = [block for block in message_blocks if block.get("type") != "actions"]

    with pytest.raises(IMCardEventDecodingError):
        SlackIMProviderAdapter.card_event_decoder().decode(_event(callback))


def test_decoder_rejects_invoked_action_missing_from_sender_owned_actions_block() -> None:
    callback = _fixture(_WEBHOOK_FIXTURE)
    actions_block = next(block for block in _message_blocks(callback) if block.get("type") == "actions")
    elements = actions_block["elements"]
    assert isinstance(elements, list)
    button = elements[0]
    assert isinstance(button, dict)
    button["action_id"] = "other-action"
    metadata = json.loads(button["value"])
    assert isinstance(metadata, dict)
    metadata["action_id"] = "other-action"
    button["value"] = json.dumps(metadata)

    with pytest.raises(IMCardEventDecodingError):
        SlackIMProviderAdapter.card_event_decoder().decode(_event(callback))


@pytest.mark.parametrize(
    "foreign_block_id",
    [
        pytest.param("__dify.input.legacy", id="input-near-id"),
        pytest.param("__dify.input.01", id="input-noncanonical-ordinal"),
        pytest.param("__dify.actions.legacy", id="actions-near-id"),
    ],
)
def test_decoder_allows_near_reserved_id_on_foreign_message_block(foreign_block_id: str) -> None:
    callback = _fixture(_WEBHOOK_FIXTURE)
    _message_blocks(callback).insert(0, {"type": "section", "block_id": foreign_block_id})

    decoded = SlackIMProviderAdapter.card_event_decoder().decode(_event(callback))

    assert isinstance(decoded, IMCardEvent)
    assert decoded.inputs == {"说明📝": "你好，世界 🌍", "选择🌐": "选项 β"}


def test_decoder_rejects_extra_dify_input_state() -> None:
    callback = _fixture(_WEBHOOK_FIXTURE)
    _state_values(callback)["__dify.input.2"] = {"unexpected": {"type": "plain_text_input", "value": "unexpected"}}

    with pytest.raises(IMCardEventDecodingError):
        SlackIMProviderAdapter.card_event_decoder().decode(_event(callback))


def test_decoder_rejects_state_action_id_mismatched_with_message_schema() -> None:
    callback = _fixture(_WEBHOOK_FIXTURE)
    text_state = _state_values(callback)["__dify.input.0"]
    assert isinstance(text_state, dict)
    text_state["renamed"] = text_state.pop("说明📝")

    with pytest.raises(IMCardEventDecodingError):
        SlackIMProviderAdapter.card_event_decoder().decode(_event(callback))


def test_decoder_rejects_input_block_id_not_matching_form_ordinal() -> None:
    callback = _fixture(_WEBHOOK_FIXTURE)
    _input_blocks(callback)[0]["block_id"] = "__dify.input.2"
    state_values = _state_values(callback)
    state_values["__dify.input.2"] = state_values.pop("__dify.input.0")

    with pytest.raises(IMCardEventDecodingError):
        SlackIMProviderAdapter.card_event_decoder().decode(_event(callback))


def test_decoder_rejects_duplicate_expected_input_action_ids() -> None:
    callback = _fixture(_WEBHOOK_FIXTURE)
    element = _input_blocks(callback)[1]["element"]
    assert isinstance(element, dict)
    element["action_id"] = "说明📝"

    with pytest.raises(IMCardEventDecodingError):
        SlackIMProviderAdapter.card_event_decoder().decode(_event(callback))


def test_decoder_rejects_state_type_mismatched_with_message_schema() -> None:
    callback = _fixture(_WEBHOOK_FIXTURE)
    element = _input_blocks(callback)[0]["element"]
    assert isinstance(element, dict)
    element["type"] = "static_select"

    with pytest.raises(IMCardEventDecodingError):
        SlackIMProviderAdapter.card_event_decoder().decode(_event(callback))


def test_decoder_normalizes_explicit_null_text_input() -> None:
    callback = _fixture(_WEBHOOK_FIXTURE)
    text_state = _state_values(callback)["__dify.input.0"]
    assert isinstance(text_state, dict)
    text_element_state = text_state["说明📝"]
    assert isinstance(text_element_state, dict)
    text_element_state["value"] = None

    decoded = SlackIMProviderAdapter.card_event_decoder().decode(_event(callback))

    assert isinstance(decoded, IMCardEvent)
    assert decoded.inputs == {"说明📝": None, "选择🌐": "选项 β"}


def test_decoder_normalizes_explicit_null_static_select_selection() -> None:
    callback = _fixture(_WEBHOOK_FIXTURE)
    select_state = _state_values(callback)["__dify.input.1"]
    assert isinstance(select_state, dict)
    select_element_state = select_state["选择🌐"]
    assert isinstance(select_element_state, dict)
    select_element_state["selected_option"] = None

    decoded = SlackIMProviderAdapter.card_event_decoder().decode(_event(callback))

    assert isinstance(decoded, IMCardEvent)
    assert decoded.inputs == {"说明📝": "你好，世界 🌍", "选择🌐": None}


@pytest.mark.parametrize(
    ("provider", "event_type"),
    [
        (IMProvider.SLACK, "message"),
        (IMProvider.MS_TEAMS, "block_actions"),
    ],
)
def test_authenticated_non_card_events_are_unrecognized(provider: IMProvider, event_type: str) -> None:
    event = AuthenticatedIMEvent(
        provider=provider,
        provider_tenant_id="tenant",
        event_id=None,
        event_type=event_type,
        occurred_at=None,
        received_at=_RECEIVED_AT,
        ingress_kind=IMEventIngressKind.WEBHOOK,
        payload="not parsed for non-card events",
    )

    result = SlackIMProviderAdapter.card_event_decoder().decode(event)

    assert isinstance(result, UnrecognizedIMEvent)


def test_recognized_card_with_invalid_json_raises_safe_error() -> None:
    sensitive_marker = "sensitive-callback-marker"
    event = AuthenticatedIMEvent(
        provider=IMProvider.SLACK,
        provider_tenant_id="tenant",
        event_id=None,
        event_type="block_actions",
        occurred_at=None,
        received_at=_RECEIVED_AT,
        ingress_kind=IMEventIngressKind.WEBHOOK,
        payload=f'{{"submitted":"{sensitive_marker}"',
    )

    with pytest.raises(IMCardEventDecodingError) as captured:
        SlackIMProviderAdapter.card_event_decoder().decode(event)

    error = captured.value
    assert sensitive_marker not in str(error)
    assert sensitive_marker not in repr(error)
    assert vars(error) == {}
    assert error.__cause__ is None
    assert error.__context__ is None


@pytest.mark.parametrize(
    ("fixture_path", "ingress_kind", "non_finite_value"),
    [
        pytest.param(_WEBHOOK_FIXTURE, IMEventIngressKind.WEBHOOK, float("nan"), id="webhook-nan"),
        pytest.param(_SOCKET_MODE_FIXTURE, IMEventIngressKind.STREAM, float("-inf"), id="socket-negative-infinity"),
    ],
)
def test_recognized_card_rejects_non_finite_json_constants(
    fixture_path: Path,
    ingress_kind: IMEventIngressKind,
    non_finite_value: float,
) -> None:
    sensitive_marker = "non-finite-sensitive-marker"
    callback = _fixture(fixture_path)
    callback["ignored_extra"] = {"number": non_finite_value, "marker": sensitive_marker}

    with pytest.raises(IMCardEventDecodingError) as captured:
        SlackIMProviderAdapter.card_event_decoder().decode(_event(callback, ingress_kind=ingress_kind))

    assert sensitive_marker not in str(captured.value)
    assert sensitive_marker not in repr(captured.value)


@pytest.mark.parametrize(
    "raw_json_value",
    [
        pytest.param("1" * (sys.get_int_max_str_digits() + 1), id="oversized-integer"),
        pytest.param(
            "[" * (sys.getrecursionlimit() * 20) + "null" + "]" * (sys.getrecursionlimit() * 20),
            id="excessive-nesting",
        ),
    ],
)
def test_recognized_card_maps_json_parser_implementation_limits_to_safe_error(raw_json_value: str) -> None:
    with pytest.raises(IMCardEventDecodingError) as captured:
        SlackIMProviderAdapter.card_event_decoder().decode(_event_with_raw_json_extra(raw_json_value))

    error = captured.value
    assert vars(error) == {}
    assert error.__cause__ is None
    assert error.__context__ is None


@pytest.mark.parametrize("raw_json_value", ["1e400", "-1e400"])
def test_recognized_card_rejects_exponents_that_decode_to_non_finite_floats(raw_json_value: str) -> None:
    with pytest.raises(IMCardEventDecodingError):
        SlackIMProviderAdapter.card_event_decoder().decode(_event_with_raw_json_extra(raw_json_value))


def test_recognized_card_accepts_json_safe_finite_exponent() -> None:
    decoded = SlackIMProviderAdapter.card_event_decoder().decode(_event_with_raw_json_extra("1e300"))

    assert isinstance(decoded, IMCardEvent)
    assert decoded.inputs == {"说明📝": "你好，世界 🌍", "选择🌐": "选项 β"}


def _remove_actor(callback: dict[str, object]) -> None:
    callback.pop("user")


def _set_wrong_actor_type(callback: dict[str, object]) -> None:
    callback["user"] = {"id": 42}


def _append_non_dify_action(callback: dict[str, object]) -> None:
    actions = callback["actions"]
    assert isinstance(actions, list)
    actions.append(
        {
            "type": "button",
            "block_id": "foreign.actions",
            "action_id": "foreign_action",
            "value": "foreign-value",
        }
    )


def _remove_state(callback: dict[str, object]) -> None:
    callback.pop("state")


def _make_input_state_ambiguous(callback: dict[str, object]) -> None:
    state = callback["state"]
    assert isinstance(state, dict)
    values = state["values"]
    assert isinstance(values, dict)
    values["__dify.input.0"] = {
        "说明📝": {"type": "plain_text_input", "value": "first"},
        "duplicate": {"type": "plain_text_input", "value": "second"},
    }


def _set_unsupported_state_type(callback: dict[str, object]) -> None:
    state = callback["state"]
    assert isinstance(state, dict)
    values = state["values"]
    assert isinstance(values, dict)
    values["__dify.input.0"] = {"说明📝": {"type": "checkboxes", "selected_options": list[object]()}}


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(_remove_actor, id="missing-actor"),
        pytest.param(_set_wrong_actor_type, id="wrong-actor-type"),
        pytest.param(_append_non_dify_action, id="multiple-actions-including-dify"),
        pytest.param(_remove_state, id="missing-state"),
        pytest.param(_make_input_state_ambiguous, id="ambiguous-input-state"),
        pytest.param(_set_unsupported_state_type, id="unsupported-input-state"),
    ],
)
def test_decoder_rejects_missing_wrong_or_ambiguous_callback_facts(
    mutate: Callable[[dict[str, object]], None],
) -> None:
    callback = _fixture(_WEBHOOK_FIXTURE)
    mutate(callback)

    with pytest.raises(IMCardEventDecodingError):
        SlackIMProviderAdapter.card_event_decoder().decode(_event(callback))


@pytest.mark.parametrize(
    "metadata",
    [
        pytest.param("not-json", id="invalid-json"),
        pytest.param(json.dumps({"version": 1, "action_id": "批准✅"}), id="missing-token"),
        pytest.param(
            json.dumps({"version": 1, "action_id": "批准✅", "correlation_token": 42}),
            id="wrong-token-type",
        ),
        pytest.param(
            json.dumps({"version": 2, "action_id": "批准✅", "correlation_token": "token"}),
            id="unsupported-version",
        ),
    ],
)
def test_decoder_rejects_invalid_button_metadata(metadata: str) -> None:
    callback = _fixture(_WEBHOOK_FIXTURE)
    actions = callback["actions"]
    assert isinstance(actions, list)
    actions[0]["value"] = metadata

    with pytest.raises(IMCardEventDecodingError):
        SlackIMProviderAdapter.card_event_decoder().decode(_event(callback))


def test_callback_reads_additive_metadata_without_changing_the_event() -> None:
    callback = _fixture(_WEBHOOK_FIXTURE)
    expected = SlackIMProviderAdapter.card_event_decoder().decode(_event(callback))
    actions = callback["actions"]
    assert isinstance(actions, list)
    metadata = json.loads(actions[0]["value"])
    actions[0]["value"] = json.dumps(
        {**metadata, "future_optional": None, "future_extension": {"nested": {"optional": None}}}
    )
    event = _event(callback)
    original = event.payload

    assert SlackIMProviderAdapter.card_event_decoder().decode(event) == expected
    assert event.payload == original


def test_decoder_requires_outer_and_embedded_action_identity_to_agree() -> None:
    callback = _fixture(_WEBHOOK_FIXTURE)
    actions = callback["actions"]
    assert isinstance(actions, list)
    actions[0]["action_id"] = "拒绝"

    with pytest.raises(IMCardEventDecodingError):
        SlackIMProviderAdapter.card_event_decoder().decode(_event(callback))


def test_decoder_rejects_malformed_socket_mode_envelope() -> None:
    callback = _fixture(_SOCKET_MODE_FIXTURE)
    callback["payload"] = "wrong-type"

    with pytest.raises(IMCardEventDecodingError):
        SlackIMProviderAdapter.card_event_decoder().decode(_event(callback, ingress_kind=IMEventIngressKind.STREAM))


def test_recognition_models_ignore_extra_fields() -> None:
    callback = _fixture(_WEBHOOK_FIXTURE)
    callback["ignored_extra"] = {"unexpected": True}
    payload = _SlackCardCodec._JSON_OBJECT_ADAPTER.validate_python(callback, strict=True)

    recognition = _SlackCardCodec._recognize_submission(payload)

    assert recognition is not None
    assert recognition.has_dify_submission_action is True
    assert _SlackCardCodec._RecognitionPayload.model_config.get("extra") == "ignore"
    assert _SlackCardCodec._RecognitionAction.model_config.get("extra") == "ignore"
    assert recognition.model_extra is None
    assert all(
        action.model_extra is None
        for action in recognition.actions
        if isinstance(action, _SlackCardCodec._RecognitionAction)
    )


def test_decoder_validates_recognized_payload_without_recognition_model_dump(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _fail_model_dump(self: object, *args: object, **kwargs: object) -> object:
        del self, args, kwargs
        raise AssertionError("_RecognitionPayload.model_dump should not be called during decode")

    monkeypatch.setattr(_SlackCardCodec._RecognitionPayload, "model_dump", _fail_model_dump)
    decoder = SlackIMProviderAdapter.card_event_decoder()

    webhook_result = decoder.decode(_event(_fixture(_WEBHOOK_FIXTURE)))
    socket_result = decoder.decode(_event(_fixture(_SOCKET_MODE_FIXTURE), ingress_kind=IMEventIngressKind.STREAM))

    expected = IMCardEvent(
        provider_user_id=ProviderUserId("U012SANITIZED"),
        action_id="批准✅",
        inputs={"说明📝": "你好，世界 🌍", "选择🌐": "选项 β"},
        correlation_token=CorrelationToken("关联令牌-🌍"),
    )
    assert webhook_result == expected
    assert socket_result == expected


def test_decoder_rejects_mixed_dify_and_non_string_block_id_actions() -> None:
    callback = _fixture(_WEBHOOK_FIXTURE)
    actions = callback["actions"]
    assert isinstance(actions, list)
    actions.append({"block_id": 123, "type": "button", "action_id": "foreign_action", "value": "foreign-value"})

    with pytest.raises(IMCardEventDecodingError):
        SlackIMProviderAdapter.card_event_decoder().decode(_event(callback))
