from core.prompt.simple_prompt_transform import ModelMode
from core.prompt.utils.prompt_message_util import PromptMessageUtil
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    AudioPromptMessageContent,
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


def test_short_image_url_is_preserved_when_saving_prompt() -> None:
    # `data` is a property that returns `url` when set. A short url makes the
    # saved `data` short enough that the old `data[:10] + mark + data[-10:]`
    # truncation would have duplicated it (e.g. "abc" -> "abc...[TRUNCATED]...abc").
    prompt = UserPromptMessage(
        content=[
            ImagePromptMessageContent(
                url="abc",
                format="jpg",
                mime_type="image/jpeg",
                detail=ImagePromptMessageContent.DETAIL.LOW,
            )
        ]
    )

    saved = PromptMessageUtil.prompt_messages_to_prompt_for_saving(ModelMode.CHAT, [prompt])

    assert saved[0]["files"][0]["data"] == "abc"


def test_short_audio_url_is_preserved_when_saving_prompt() -> None:
    prompt = UserPromptMessage(
        content=[
            AudioPromptMessageContent(
                url="abc",
                format="mp3",
                mime_type="audio/mpeg",
            )
        ]
    )

    saved = PromptMessageUtil.prompt_messages_to_prompt_for_saving(ModelMode.CHAT, [prompt])

    assert saved[0]["files"][0]["data"] == "abc"


def test_long_media_data_is_still_truncated_when_saving_prompt() -> None:
    long_url = "https://example.com/image.jpg"
    prompt = UserPromptMessage(
        content=[
            ImagePromptMessageContent(
                url=long_url,
                format="jpg",
                mime_type="image/jpeg",
                detail=ImagePromptMessageContent.DETAIL.LOW,
            )
        ]
    )

    saved = PromptMessageUtil.prompt_messages_to_prompt_for_saving(ModelMode.CHAT, [prompt])

    truncated = saved[0]["files"][0]["data"]
    assert "...[TRUNCATED]..." in truncated
    assert truncated == long_url[:10] + "...[TRUNCATED]..." + long_url[-10:]
