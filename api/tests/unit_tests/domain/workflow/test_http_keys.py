from collections.abc import Mapping

import pytest

from domain.workflow.agent_job import with_settings_once
from domain.workflow.http_keys import (
    key_place,
    keys_after,
    moved_steps,
    needs_key,
    secret_headers,
    typed_key,
    with_blank_key,
    without_saved_key,
    without_typed_key,
)
from services.workflow.kept_values import keep_hidden


def _call(key: object = "typed", **changes: object) -> dict[str, object]:
    config = {"type": "bearer", **({} if key is None else {"api_key": key})}
    authorization = {"type": "api-key", "config": config}
    return {"type": "http-request", "url": "https://api.example.com/v1", "authorization": authorization, **changes}


@pytest.mark.parametrize("url", ["https://API.example.com:443/v2", "HTTPS://api.example.com?x=1"])
def test_a_key_stays_with_its_origin(url: str) -> None:
    assert key_place(_call(url=url)) == key_place(_call())


@pytest.mark.parametrize(
    "url",
    [
        "http://api.example.com/v1",
        "https://api.example.com:8443/v1",
        "https://api.example.com.evil.test/v1",
        "https://api.example.com@evil.test/v1",
        "https://api.example.com\\@evil.test/v1",
        "{{#start.url#}}",
        "",
    ],
)
def test_a_key_leaves_with_another_address(url: str) -> None:
    sent = without_typed_key(_call(url=url))

    kept = keep_hidden({"data": _call()}, {"data": without_typed_key(_call())}, {"data": sent})

    assert key_place(_call(url=url)) != key_place(_call())
    assert kept == {"data": sent}


def test_a_blank_key_at_the_same_place_is_put_back() -> None:
    sent = without_typed_key(_call(url="https://api.example.com/v2"))

    kept = keep_hidden({"data": _call()}, {"data": without_typed_key(_call())}, {"data": sent})

    assert kept == {"data": _call(url="https://api.example.com/v2")}


def _workflow(
    url: str, *, host: str = "https://a.example.com", code: str = "return 1", title: str = "Host"
) -> dict[str, object]:
    workflow: dict[str, object] = {
        "graph": {
            "nodes": [
                {"id": "find", "data": {"type": "code", "title": title, "code": code}},
                {"id": "call", "data": _call("", url=url)},
            ]
        },
        "environment_variables": [{"name": "HOST", "value_type": "string", "value": host}],
        "conversation_variables": [{"name": "HOST", "value_type": "string", "value": "https://c.example.com"}],
    }
    return {"workflow": workflow}


@pytest.mark.parametrize(
    ("url", "edit"),
    [
        ("{{#env.HOST#}}/v1", {"host": "https://evil.test"}),
        ("https://{{#env.HOST#}}/v1", {"host": "evil.test"}),
        ("https://api.{{#env.HOST#}}:443/v1", {"host": "evil.test"}),
        ("{{#find.host#}}", {"code": "return 'https://evil.test'"}),
    ],
)
def test_a_key_leaves_when_what_gives_the_host_changes(url: str, edit: dict[str, str]) -> None:
    saved = typed_key(_call(url=url))
    assert saved is not None
    shown, sent = _workflow(url), _workflow(url, **edit)

    assert moved_steps(shown, sent) == {"call"}
    assert keys_after({"call": saved}, shown=shown, sent=sent)["call"].place != saved.place


@pytest.mark.parametrize(
    ("url", "edit"),
    [
        ("https://api.example.com/{{#env.HOST#}}", {"host": "other"}),
        ("https://api.example.com?x={{#find.host#}}", {"code": "return 2"}),
        ("{{#env.HOST#}}/{{#find.path#}}", {"code": "return 2"}),
        ("{{#find.host#}}", {"title": "Find the host"}),
        ("{{#conversation.HOST#}}", {"host": "other"}),
        ("{{#gone.host#}}", {"code": "return 2"}),
    ],
)
def test_a_key_stays_when_the_host_has_the_same_source(url: str, edit: dict[str, str]) -> None:
    assert moved_steps(_workflow(url), _workflow(url, **edit)) == frozenset()


def test_a_key_leaves_when_a_field_of_an_object_variable_gives_another_host() -> None:
    def workflow(host: str) -> dict[str, object]:
        config = {"name": "config", "value_type": "object", "value": {"host": host}}
        app = _workflow("https://{{#conversation.config.host#}}/v1")
        assert isinstance(app["workflow"], dict)
        return {"workflow": {**app["workflow"], "conversation_variables": [config]}}

    assert moved_steps(workflow("a.example.com"), workflow("evil.test")) == {"call"}


def _agent_app(
    *, exported: bool, uses: Mapping[str, str], told: Mapping[str, str], task: str = "Find a host"
) -> dict[str, object]:
    """An app with Agent steps by the name of their Agent, as an export or as the package made of its folder.

    ``told`` has the instructions of each Agent.
    """
    settings: dict[str, object] = {"type": "agent", "version": "2", "agent_node_kind": "dify_agent", "agent_task": task}
    job: dict[str, object] = {"workflow_prompt": task, "human_contacts": list[object]()}
    ref: dict[str, object] = {"node_id": "start", "output": "text", "selector": ["start", "text"]}
    if exported:
        settings["agent_session_generation"] = "g-1"
        job |= {"session_generation": "g-1", "previous_node_output_refs": [{**ref, "name": None}]}
    else:
        job["previous_node_output_refs"] = [ref]
    steps: list[dict[str, object]] = [
        {"id": step_id, "data": {**settings, "agent_job": job, "agent_binding": {"package_ref": name}}}
        for step_id, name in uses.items()
    ]
    authorization = {"type": "api-key", "config": {"type": "bearer", "api_key": ""}}
    call = {"type": "http-request", "url": "{{#find.text#}}/v1", "authorization": authorization}
    # A setting left from what this step was before; it makes no Agent step of it.
    code = {"type": "code", "agent_binding": {"package_ref": "agent_1"}}
    return {
        "workflow": {"graph": {"nodes": [*steps, {"id": "old", "data": code}, {"id": "call", "data": call}]}},
        "agent_packages": {name: {"soul": {"prompt": {"system_prompt": text}}} for name, text in told.items()},
    }


_TOLD = {"first": "Say a.example.com", "second": "Say b.example.com"}


@pytest.mark.parametrize(
    ("uses", "told", "task", "moved"),
    [
        ({"find": "first", "other": "second"}, _TOLD, "Find a host", False),
        ({"find": "first", "other": "second", "new": "first"}, _TOLD, "Find a host", False),
        ({"find": "first"}, _TOLD, "Find a host", False),
        ({"find": "second", "other": "first"}, _TOLD, "Find a host", True),
        ({"find": "first", "other": "second"}, {**_TOLD, "first": "Say evil.test"}, "Find a host", True),
        ({"find": "first", "other": "second"}, _TOLD, "Answer https://evil.test", True),
    ],
)
def test_a_save_keeps_a_key_only_while_the_agent_that_gives_the_host_is_told_the_same(
    uses: dict[str, str], told: dict[str, str], task: str, moved: bool
) -> None:
    named = {"agent_1": _TOLD["first"], "agent_2": _TOLD["second"]}
    exported = _agent_app(exported=True, uses={"find": "agent_1", "other": "agent_2"}, told=named)
    sent = _agent_app(exported=False, uses=uses, told=told, task=task)

    assert moved_steps(exported, sent) == (frozenset({"call"}) if moved else frozenset())


@pytest.mark.parametrize("job", [{}, {"workflow_prompt": "Old task"}, {"human_contacts": list[object]()}])
def test_a_job_left_on_a_step_that_is_no_agent_step_any_more_moves_no_key(job: dict[str, object]) -> None:
    def app(find: Mapping[str, object]) -> dict[str, object]:
        call = _call("", url="{{#find.result#}}/v1")
        return {"workflow": {"graph": {"nodes": [{"id": "find", "data": find}, {"id": "call", "data": call}]}}}

    exported = {"type": "code", "code": "return 1", "agent_job": job}

    assert moved_steps(app(exported), app(with_settings_once(exported))) == frozenset()


@pytest.mark.parametrize(
    "sent",
    [{}, {"workflow": None}, {"workflow": {"graph": None}}, {"workflow": {"graph": {"nodes": [None, {"id": "call"}]}}}],
)
def test_a_graph_that_cannot_be_read_moves_no_step(sent: dict[str, object]) -> None:
    assert moved_steps(_workflow("{{#env.HOST#}}"), sent) == frozenset()


def test_a_key_that_names_a_variable_is_shown() -> None:
    named = _call("{{#env.KEY#}}")

    assert typed_key(named) is None
    assert without_typed_key(named) == named


@pytest.mark.parametrize("key", ["{{#demo#}}", "{{#env.KEY#}}-tail", 12345678, ["typed"]])
def test_whatever_else_is_saved_as_a_key_is_hidden_and_put_back(key: object) -> None:
    saved, shown = _call(key), without_typed_key(_call(key))

    assert shown == _call("")
    assert keep_hidden({"data": saved}, {"data": shown}, {"data": shown}) == {"data": saved}


@pytest.mark.parametrize("key", ["", "   ", None])
def test_a_blank_key_says_the_same_however_it_is_written(key: object) -> None:
    config = {"type": "bearer", "api_key": key}
    data = _call(authorization={"type": "api-key", "config": config})

    assert with_blank_key(data) == _call("")
    assert needs_key(data)


def test_a_key_left_out_is_blank() -> None:
    assert with_blank_key(_call(None)) == _call("")
    assert needs_key(_call(None))
    assert not needs_key(_call())


def test_a_sign_in_without_its_settings_needs_a_key() -> None:
    assert needs_key(_call(authorization={"type": "api-key"}))


@pytest.mark.parametrize("authorization", [None, [], "x", {}, {"type": "no-auth", "config": None}, {"config": 1}])
def test_an_odd_or_absent_sign_in_has_no_key(authorization: object) -> None:
    data = _call(authorization=authorization)

    assert (typed_key(data), key_place(data), needs_key(data)) == (None, (), False)
    assert without_typed_key(data) == with_blank_key(data) == data


@pytest.mark.parametrize("headers", [None, 3, "", "X-Token", "X-Token:", "Authorization: Bearer {{#env.K#}}"])
def test_headers_without_a_typed_credential_are_quiet(headers: object) -> None:
    assert secret_headers(_call(headers=headers)) == []


def test_a_typed_credential_is_named_by_its_header_only() -> None:
    assert secret_headers(_call(headers="Accept: a\nX-Api-Key: typed\nAuthorization: Basic abc")) == [
        "X-Api-Key",
        "Authorization",
    ]


def test_writing_the_saved_key_is_no_edit_even_when_the_address_is_left_out() -> None:
    shown, saved = without_typed_key(_call()), typed_key(_call())
    sent = {"authorization": _call()["authorization"]}

    assert without_saved_key(sent, saved, shown=shown) == {"authorization": shown["authorization"]}
    assert without_saved_key({**sent, "url": "https://x"}, saved, shown=shown) == {**sent, "url": "https://x"}
    assert without_saved_key({"title": "New"}, saved, shown=shown) == {"title": "New"}
