from core.prompt.simple_prompt_transform import ModelMode
from core.prompt.utils.prompt_message_util import PromptMessageUtil
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    AudioPromptMessageContent,
    DocumentPromptMessageContent,
    ImagePromptMessageContent,
    TextPromptMessageContent,
    ToolPromptMessage,
    UserPromptMessage,
)


def test_dump_prompt_message() -> None:
    example_url = "https://example.com/image.jpg"
    prompt = UserPromptMessage(
        content=[
            ImagePromptMessageContent(
                url=example_url,
                format="jpeg",
                mime_type="image/jpeg",
            )
        ]
    )
    data = prompt.model_dump()
    assert data["content"][0].get("url") == example_url


def test_prompt_messages_to_prompt_for_saving_chat_mode() -> None:
    chat_messages = [
        UserPromptMessage(
            content=[
                TextPromptMessageContent(data="hello "),
                ImagePromptMessageContent(
                    url="https://example.com/image1.jpg",
                    format="jpg",
                    mime_type="image/jpeg",
                    detail=ImagePromptMessageContent.DETAIL.HIGH,
                ),
                AudioPromptMessageContent(
                    url="https://example.com/audio1.mp3",
                    format="mp3",
                    mime_type="audio/mpeg",
                ),
                TextPromptMessageContent(data="world"),
            ]
        ),
        AssistantPromptMessage(
            content="assistant-text",
            tool_calls=[
                {
                    "id": "tool-1",
                    "type": "function",
                    "function": {"name": "search", "arguments": '{"q":"python"}'},
                }
            ],
        ),
        ToolPromptMessage(content="tool-output", name="search", tool_call_id="tool-1"),
        UserPromptMessage.model_construct(role="unknown", content="skip"),  # type: ignore[arg-type]
    ]

    prompts = PromptMessageUtil.prompt_messages_to_prompt_for_saving(ModelMode.CHAT, chat_messages)

    assert prompts == [
        {
            "role": "user",
            "text": "hello world",
            "files": [
                {"type": "image", "data": "https://ex...[TRUNCATED]...image1.jpg", "detail": "high"},
                {"type": "audio", "data": "https://ex...[TRUNCATED]...audio1.mp3", "format": "mp3"},
            ],
        },
        {
            "role": "assistant",
            "text": "assistant-text",
            "files": [],
            "tool_calls": [
                {
                    "id": "tool-1",
                    "type": "function",
                    "function": {"name": "search", "arguments": '{"q":"python"}'},
                }
            ],
        },
        {"role": "tool", "text": "tool-output", "files": []},
    ]


def test_prompt_messages_to_prompt_for_saving_completion_mode_with_and_without_files() -> None:
    completion_message_with_files = UserPromptMessage(
        content=[
            TextPromptMessageContent(data="first "),
            TextPromptMessageContent(data="second"),
            ImagePromptMessageContent(
                url="https://example.com/image2.jpg",
                format="jpg",
                mime_type="image/jpeg",
                detail=ImagePromptMessageContent.DETAIL.LOW,
            ),
        ]
    )
    prompts = PromptMessageUtil.prompt_messages_to_prompt_for_saving(
        ModelMode.COMPLETION, [completion_message_with_files]
    )
    assert prompts == [
        {
            "role": "user",
            "text": "first second",
            "files": [{"type": "image", "data": "https://ex...[TRUNCATED]...image2.jpg", "detail": "low"}],
        }
    ]

    completion_message_text_only = UserPromptMessage(content="plain text")
    prompts = PromptMessageUtil.prompt_messages_to_prompt_for_saving(
        ModelMode.COMPLETION, [completion_message_text_only]
    )
    assert prompts == [{"role": "user", "text": "plain text"}]


def test_prompt_messages_to_prompt_for_saving_completion_mode_with_non_image_files() -> None:
    # Completion-mode prompts can carry any uploaded file type, like chat-mode prompts.
    # Only images have a `detail`, so non-image files must not be saved as images.
    completion_message = UserPromptMessage(
        content=[
            AudioPromptMessageContent(
                url="https://example.com/audio1.mp3",
                format="mp3",
                mime_type="audio/mpeg",
            ),
            DocumentPromptMessageContent(
                url="https://example.com/report.pdf",
                format="pdf",
                mime_type="application/pdf",
            ),
            TextPromptMessageContent(data="summarize"),
        ]
    )

    prompts = PromptMessageUtil.prompt_messages_to_prompt_for_saving(ModelMode.COMPLETION, [completion_message])

    assert prompts == [
        {
            "role": "user",
            "text": "summarize",
            "files": [
                {
                    "type": "audio",
                    "data": "https://ex...[TRUNCATED]...audio1.mp3",
                    "format": "mp3",
                }
            ],
        }
    ]
