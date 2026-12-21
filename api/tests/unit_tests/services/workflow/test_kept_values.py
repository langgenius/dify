import pytest

from services.workflow.kept_values import keep_hidden


def _tool(provider: str, account: str | None) -> dict[str, object]:
    return {"provider_id": provider, "tool_name": "post", "credential_ref": account}


def test_a_value_left_as_shown_keeps_the_saved_one() -> None:
    saved = {"nodes": [{"id": "post", "data": {"type": "tool", "credential_id": "node-acct", "title": "Post"}}]}
    shown = {"nodes": [{"id": "post", "data": {"type": "tool", "title": "Post"}}]}
    sent = {"nodes": [{"id": "post", "data": {"type": "tool", "title": "Post to Slack"}}]}

    assert keep_hidden(saved, shown, sent) == {
        "nodes": [{"id": "post", "data": {"type": "tool", "title": "Post to Slack", "credential_id": "node-acct"}}]
    }


def test_a_value_the_editor_changed_wins() -> None:
    saved = {"value": "s3cr3t", "name": "TOKEN"}
    shown = {"value": "", "name": "TOKEN"}

    assert keep_hidden(saved, shown, {"value": "new", "name": "TOKEN"}) == {"value": "new", "name": "TOKEN"}


def test_a_replaced_item_gets_none_of_the_saved_items_private_values() -> None:
    saved = {"nodes": [{"id": "post", "data": {"type": "tool", "provider_id": "slack", "credential_id": "node-acct"}}]}
    shown = {"nodes": [{"id": "post", "data": {"type": "tool", "provider_id": "slack"}}]}
    sent = {"nodes": [{"id": "post", "data": {"type": "tool", "provider_id": "github"}}]}

    assert keep_hidden(saved, shown, sent) == sent


def test_reordered_items_keep_their_own_private_values() -> None:
    saved = {"dify_tools": [_tool("slack", "acct-1"), _tool("github", "acct-2")]}
    shown = {"dify_tools": [_tool("slack", None), _tool("github", None)]}
    sent = {"dify_tools": [_tool("github", None), _tool("slack", None)]}

    assert keep_hidden(saved, shown, sent) == {"dify_tools": [_tool("github", "acct-2"), _tool("slack", "acct-1")]}


def test_two_items_of_one_identity_that_changed_keep_nothing() -> None:
    saved = {"dify_tools": [_tool("slack", "acct-1"), _tool("slack", "acct-2")]}
    shown = {"dify_tools": [_tool("slack", None), _tool("slack", None)]}
    sent = {"dify_tools": [{**_tool("slack", None), "enabled": False}, {**_tool("slack", None), "enabled": True}]}

    assert keep_hidden(saved, shown, sent) == sent


def test_a_value_of_another_type_is_not_the_one_that_was_shown() -> None:
    kept = keep_hidden({"limit": False, "on": True}, {"limit": False, "on": True}, {"limit": 0, "on": 1})

    assert [type(value) for value in kept.values()] == [int, int]


@pytest.mark.parametrize("sent", [None, [], "text", 3])
def test_a_value_of_another_shape_is_taken_as_sent(sent: object) -> None:
    assert keep_hidden({"credential_id": "acct"}, {}, sent) == sent


def test_nothing_is_changed_in_place() -> None:
    saved = {"nodes": [{"id": "a", "data": {"type": "tool", "credential_id": "x"}}]}
    shown = {"nodes": [{"id": "a", "data": {"type": "tool"}}]}
    sent = {"nodes": [{"id": "a", "data": {"type": "tool", "title": "A"}}]}

    kept = keep_hidden(saved, shown, sent)
    kept["nodes"][0]["data"]["credential_id"] = "changed"

    assert saved["nodes"][0]["data"]["credential_id"] == "x"
    assert "credential_id" not in sent["nodes"][0]["data"]
