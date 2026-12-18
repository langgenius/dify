from collections.abc import Iterator

import pytest

from core.dify_builder.models import ConversationItem, DifyBuilderContext
from core.dify_builder.state import PcState
from services.dify_builder.agent import chat, llm


def test_respond_does_not_replace_an_already_streamed_partial_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    def partial_stream(*_args: object, **_kwargs: object) -> Iterator[str]:
        yield "Partial"
        raise RuntimeError("stream failed")

    monkeypatch.setattr(chat.llm, "invoke_text_stream", partial_stream)
    deltas: list[str] = []

    with pytest.raises(RuntimeError, match="stream failed"):
        chat.respond(
            object(),
            {},
            PcState.FIX_AWAIT_APPROVAL,
            DifyBuilderContext(),
            [],
            {"nodes": [], "edges": []},
            "Explain the repair",
            deltas.append,
        )

    assert deltas == ["Partial"]


def test_respond_keeps_dynamic_history_and_ignores_legacy_notices(monkeypatch: pytest.MonkeyPatch) -> None:
    prompts: list[str] = []
    systems: list[str] = []

    def stream(_model: object, *, system: str, user: str, **_kwargs: object) -> Iterator[str]:
        systems.append(system)
        prompts.append(user)
        return iter(["动态 ", "response"])

    monkeypatch.setattr(chat.llm, "invoke_text_stream", stream)
    history = [
        ConversationItem(kind="user", payload={"text": "Original {{value}} <tag>"}),
        ConversationItem(kind="assistant_turn", payload={"reply_text": "Earlier dynamic response"}),
        *[ConversationItem(kind="notice", payload={"text": "Legacy recovery notice"}) for _ in range(24)],
    ]
    deltas: list[str] = []

    reply = chat.respond(
        object(), {}, PcState.BUILD_REVIEW, DifyBuilderContext(), history, {"nodes": []}, "Explain", deltas.append
    )

    assert "Original {{value}} <tag>" in prompts[0]
    assert "Earlier dynamic response" in prompts[0]
    assert "Legacy recovery notice" not in prompts[0]
    assert "must never approve, publish, revert, run, or mutate the workflow" in systems[0]
    assert "Do not claim this reply performed a new action" in systems[0]
    assert reply == "动态 response"
    assert deltas == ["动态 ", "response"]


def test_respond_uses_persisted_reply_language_for_ambiguous_input(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, str] = {}

    def stream(_model: object, *, system: str, **_kwargs: object) -> Iterator[str]:
        captured["system"] = system
        return iter(["好的"])

    monkeypatch.setattr(chat.llm, "invoke_text_stream", stream)

    reply = chat.respond(
        object(),
        {},
        PcState.FIX_AWAIT_APPROVAL,
        DifyBuilderContext(reply_language="zh-Hans"),
        [],
        {"nodes": [], "edges": []},
        "OK",
    )

    assert reply == "好的"
    assert llm.LANGUAGE_INSTRUCTION in captured["system"]
    assert (
        "If the language of the latest user message is unclear, for example because it is short, "
        "reply in the session reply language (BCP-47: zh-Hans)."
    ) in captured["system"]


def test_respond_without_persisted_reply_language_keeps_only_generic_instruction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, str] = {}

    def stream(_model: object, *, system: str, **_kwargs: object) -> Iterator[str]:
        captured["system"] = system
        return iter(["reply"])

    monkeypatch.setattr(chat.llm, "invoke_text_stream", stream)

    reply = chat.respond(
        object(),
        {},
        PcState.FIX_AWAIT_APPROVAL,
        DifyBuilderContext(),
        [],
        {"nodes": [], "edges": []},
        "Explain",
    )

    assert reply == "reply"
    assert llm.LANGUAGE_INSTRUCTION in captured["system"]
    assert "session reply language" not in captured["system"]
