from core.plugin.utils.converter import convert_parameters_to_plugin_format
from core.tools.entities.tool_entities import ToolParameter, ToolSelector
from graphon.file import File, FileTransferMethod, FileType


def _file(name: str) -> File:
    return File(
        file_type=FileType.DOCUMENT,
        transfer_method=FileTransferMethod.REMOTE_URL,
        remote_url=f"https://example.com/{name}.txt",
        filename=f"{name}.txt",
        extension=".txt",
        mime_type="text/plain",
        size=5,
    )


def _plugin_file(name: str) -> dict[str, object]:
    return {
        "dify_model_identity": "__dify__file__",
        "mime_type": "text/plain",
        "filename": f"{name}.txt",
        "extension": ".txt",
        "size": 5,
        "type": "document",
        "url": f"https://example.com/{name}.txt",
    }


def _selector(tool_name: str, credential_id: str | None) -> ToolSelector:
    return ToolSelector(
        provider_id="org/plugin/provider",
        credential_id=credential_id,
        tool_name=tool_name,
        tool_description="search tool",
        tool_configuration={"k": "v"},
        tool_parameters={
            "query": ToolSelector.Parameter(
                name="query",
                type=ToolParameter.ToolParameterType.STRING,
                required=True,
                description="search query",
                default="python",
                options=[],
            )
        },
    )


def _plugin_selector(tool_name: str, credential_id: str | None) -> dict[str, object]:
    return {
        "dify_model_identity": "__dify__tool_selector__",
        "provider_id": "org/plugin/provider",
        "credential_id": credential_id,
        "tool_name": tool_name,
        "tool_description": "search tool",
        "tool_configuration": {"k": "v"},
        "tool_parameters": {
            "query": {
                "name": "query",
                "type": "string",
                "required": True,
                "description": "search query",
                "default": "python",
                "options": [],
            }
        },
    }


def test_convert_parameters_to_plugin_format_converts_files_and_selectors() -> None:
    converted = convert_parameters_to_plugin_format(
        {
            "file": _file("a"),
            "files": [_file("a"), _file("b")],
            "selector": _selector("t1", None),
            "selectors": [_selector("t1", "cred-1"), _selector("t2", "cred-2")],
        }
    )

    assert converted == {
        "file": _plugin_file("a"),
        "files": [_plugin_file("a"), _plugin_file("b")],
        "selector": _plugin_selector("t1", None),
        "selectors": [_plugin_selector("t1", "cred-1"), _plugin_selector("t2", "cred-2")],
    }


def test_convert_parameters_to_plugin_format_keeps_other_values() -> None:
    file = _file("a")
    selector = _selector("t1", None)

    converted = convert_parameters_to_plugin_format(
        {
            "plain": 123,
            "none": None,
            "empty_list": [],
            "file_and_text": [file, "raw"],
            "selector_and_text": [selector, "raw"],
        }
    )

    assert converted == {
        "plain": 123,
        "none": None,
        "empty_list": [],
        "file_and_text": [file, "raw"],
        "selector_and_text": [selector, "raw"],
    }
