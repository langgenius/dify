"""Tests of the Markdown presented to Agent App users."""

import pytest
from markdown_it import MarkdownIt
from sqlalchemy.orm import Session

from core.app.entities.app_invoke_entities import DifyRunContext, InvokeFrom, UserFrom
from services.agent.knowledge_citations import render_knowledge_images
from services.knowledge.entities.inner_retrieval import InnerKnowledgeRetrieveCaller
from tests.helpers.unit.knowledge_images import issue_test_image


def test_only_standalone_selections_are_images_and_metadata_is_text(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An untrusted caption, repeated handle or code sample must not introduce extra image loads."""
    context = DifyRunContext(
        tenant_id="tenant-1",
        app_id="app-1",
        user_id="user-1",
        user_from=UserFrom.END_USER,
        invoke_from=InvokeFrom.WEB_APP,
    )
    caller = InnerKnowledgeRetrieveCaller(
        tenant_id=context.tenant_id,
        app_id=context.app_id,
        user_id=context.user_id,
        user_from="end-user",
        invoke_from=context.invoke_from,
        conversation_id="conversation",
        agent_run_id="run",
    )
    ref = issue_test_image(
        sqlite_session,
        monkeypatch,
        caller=caller,
        caption="Attack](https://example.invalid)\n![other](https://example.invalid/image)",
        page="<think>7",
    )
    marker = f"[[knowledge-image:{ref}]]"
    sample = f"```\n{marker}\n```\n\nEmbed {marker} in a sentence.\n\n[\n{marker}\n](#example)"
    answer = render_knowledge_images(
        f"{sample}\n\n{marker}\n{marker}", context=context, conversation_id="conversation", run_id="run"
    )
    assert answer.startswith(sample)
    assert "Attack" in answer
    assert "<think>" not in answer
    rendered = MarkdownIt().render(answer)
    assert rendered.count("<img ") == 1
    assert rendered.count("<a ") == 1
    assert 'href="#example"' in rendered
    assert 'src="https://example.invalid' not in rendered


def test_repeated_and_unknown_markers_have_a_bounded_resolution_cost() -> None:
    """Deduplicate misses across paragraphs and stop resolving after eight distinct requests."""
    context = DifyRunContext(
        tenant_id="tenant-1",
        app_id="app-1",
        user_id="user-1",
        user_from=UserFrom.END_USER,
        invoke_from=InvokeFrom.WEB_APP,
    )
    refs = [letter * 22 for letter in "_-123456789"]
    answer = "\r\n\r\n".join(f"[[knowledge-image:{ref}]]" for ref in refs for _ in range(3))
    output = render_knowledge_images(answer, context=context, conversation_id="conversation", run_id="run")
    assert output.count("Image unavailable") == 8
    assert "knowledge-image:" not in output
