"""Exercise knowledge-image resolution at the provider boundary with real file storage."""

import base64
from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image
from sqlalchemy.orm import Session

from core.app.file_access import get_current_file_access_scope
from core.workflow.file_reference import build_file_reference
from extensions.ext_storage import storage
from extensions.storage.opendal_storage import OpenDALStorage
from graphon.model_runtime.entities.message_entities import (
    ImagePromptMessageContent,
    TextPromptMessageContent,
    UserPromptMessage,
)
from services.agent.llm_runtime_gateway import resolve_agent_media_prompt_messages
from services.entities.agent_llm_inner import AgentLLMInvokeCaller, AgentLLMInvokeRequest, AgentLLMInvokeTarget
from tests.helpers.unit.knowledge_images import issue_test_image


# spec: agent-v2-backend-composition/inspect-a-retrieved-image
@pytest.mark.parametrize("send_format", ["base64", "url"])
def test_only_the_scoped_knowledge_block_gets_the_retrieved_image(
    sqlite_session: Session,
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    send_format: str,
) -> None:
    """Allow a retrieved image for an end user without granting access through any ordinary file locator."""
    config_overrides(MULTIMODAL_SEND_FORMAT=send_format, FILES_URL="https://files.example.com")
    monkeypatch.setattr(storage, "storage_runner", OpenDALStorage(scheme="fs", root=str(tmp_path)), raising=False)
    caller = AgentLLMInvokeCaller(
        invocation_id=str(uuid4()),
        agent_run_id=str(uuid4()),
        call_index=1,
        tenant_id=str(uuid4()),
        user_id=str(uuid4()),
        user_from="end-user",
        app_id=str(uuid4()),
        conversation_id=str(uuid4()),
        invoke_from="web-app",
        agent_mode="agent_app",
    )
    buffer = BytesIO()
    Image.new("RGB", (2, 1), "red").save(buffer, format="PNG")
    payload = buffer.getvalue()
    file_id = str(uuid4())
    reference = issue_test_image(sqlite_session, monkeypatch, caller=caller, file_id=file_id, size=len(payload))
    storage.save("uploads/diagram.png", payload)
    image = ImagePromptMessageContent(
        url=f"dify-file://knowledge_image/{reference}",
        mime_type="image/png",
        format="png",
        detail=ImagePromptMessageContent.DETAIL.HIGH,
    )
    request = AgentLLMInvokeRequest(
        caller=caller,
        target=AgentLLMInvokeTarget(
            provider="openai",
            model="test",
            prompt_messages=[UserPromptMessage(content=[image]).model_dump(mode="json")],
        ),
    )
    original = request.model_dump(mode="json")
    scope = get_current_file_access_scope()
    message = UserPromptMessage.model_validate(resolve_agent_media_prompt_messages(request)[0])
    assert isinstance(message.content, list)
    (block,) = message.content
    assert isinstance(block, ImagePromptMessageContent)
    assert block.detail == image.detail
    assert block.filename == "diagram.png"
    if send_format == "base64":
        assert base64.b64decode(block.base64_data) == payload
    else:
        assert block.url.startswith(f"https://files.example.com/files/{file_id}/file-preview?")
        assert "sign=" in block.url
    assert request.model_dump(mode="json") == original
    assert get_current_file_access_scope() is scope

    ordinary = image.model_copy(update={"url": f"dify-file://local_file/{build_file_reference(record_id=file_id)}"})
    request.target.prompt_messages = [UserPromptMessage(content=[image, ordinary]).model_dump(mode="json")]
    with pytest.raises(ValueError, match="Invalid upload file"):
        resolve_agent_media_prompt_messages(request)
    assert get_current_file_access_scope() is scope

    # spec: agent-v2-backend-composition/reject-an-unavailable-knowledge-image
    text = TextPromptMessageContent(data="Retrieved text")
    stale = image.model_copy(update={"url": "dify-file://knowledge_image/abcdefghijklmnopqrstuv"})
    request.target.prompt_messages = [UserPromptMessage(content=[text, stale, image]).model_dump(mode="json")]
    mixed = UserPromptMessage.model_validate(resolve_agent_media_prompt_messages(request)[0])
    assert isinstance(mixed.content, list)
    context, skipped, current = mixed.content
    assert context == text
    assert isinstance(skipped, TextPromptMessageContent)
    assert "unavailable" in skipped.data
    assert "abcdefghijklmnopqrstuv" not in skipped.data
    assert isinstance(current, ImagePromptMessageContent)
    if send_format == "base64":
        storage.delete("uploads/diagram.png")
        missing = UserPromptMessage.model_validate(resolve_agent_media_prompt_messages(request)[0])
        assert missing.content == [text, skipped, skipped]
    request.caller.conversation_id = str(uuid4())
    denied = UserPromptMessage.model_validate(resolve_agent_media_prompt_messages(request)[0])
    assert denied.content == [text, skipped, skipped]
    request.caller.agent_mode = "workflow_run"
    with pytest.raises(ValueError, match="Invalid knowledge image request"):
        resolve_agent_media_prompt_messages(request)
