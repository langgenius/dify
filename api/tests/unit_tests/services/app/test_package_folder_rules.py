from collections.abc import Collection, Mapping
from dataclasses import dataclass, field

from machinery.context import RequestContext
from models.model import AppMode
from services.app.package_folder_issues import FolderIssueCode
from services.app.package_folder_rules import SavedSignIns, StepAccount, rule_issues
from services.workflow.graph_check import inspect_graph
from services.workflow.http_keys import TypedKey, typed_key
from services.workflow.kept_values import step_identity

_CONTEXT = RequestContext("request-1", None, "account-1", "workspace-1")
_SEARCH: dict[str, object] = {"type": "tool", "provider_type": "builtin", "provider_id": "google", "tool_name": "find"}


@dataclass
class _Lookups:
    accounts: Mapping[str, StepAccount] = field(default_factory=dict)
    typed_keys: Mapping[str, TypedKey] = field(default_factory=dict)
    knowledge: Collection[str] = ()
    asked: list[Collection[str]] = field(default_factory=list)

    def usable(self, context: RequestContext, references: Collection[str]) -> Collection[str]:
        assert context == _CONTEXT
        self.asked.append(references)
        return [reference for reference in references if reference in self.knowledge]


def _step(step_id: str, data: Mapping[str, object] | str, parent: str | None = None) -> dict[str, object]:
    own = {"type": data} if isinstance(data, str) else dict(data)
    return {"id": step_id, "data": {"title": step_id, **own}, **({"parentId": parent} if parent else {})}


def _graph(*nodes: dict[str, object], links: tuple[tuple[str, str], ...] = ()) -> dict[str, object]:
    return {"nodes": list(nodes), "edges": [{"source": source, "target": target} for source, target in links]}


def _found(
    sent: Mapping[str, object], *, shown: Mapping[str, object] | None = None, lookups: _Lookups | None = None
) -> list[tuple[str, str | None]]:
    found = lookups or _Lookups()
    graph = inspect_graph(sent, mode=AppMode.WORKFLOW).view
    assert graph is not None
    sign_ins = SavedSignIns(accounts=found.accounts, typed_keys=found.typed_keys)
    issues = rule_issues(_CONTEXT, graph=graph, shown=shown or {}, sign_ins=sign_ins, knowledge_bases=found)
    assert not any(issue.stops_save for issue in issues)
    return [(issue.code, issue.node_id) for issue in issues]


def test_a_step_no_connection_leads_to_is_reported() -> None:
    sent = _graph(_step("start", "start"), _step("a", "template-transform"), _step("b", "end"), links=(("start", "a"),))

    assert _found(sent) == [(FolderIssueCode.STEP_UNREACHABLE, "b")]


def test_every_trigger_starts_a_run() -> None:
    sent = _graph(
        _step("hook", "trigger-webhook"),
        _step("daily", "trigger-schedule"),
        _step("a", "end"),
        _step("b", "end"),
        links=(("hook", "a"), ("daily", "b")),
    )

    assert _found(sent) == []


def test_steps_in_a_container_run_with_it_and_are_cut_off_with_it() -> None:
    loop = _step("loop", {"type": "loop", "start_node_id": "loopstart"})
    inside = (_step("loopstart", "loop-start", "loop"), _step("in", "template-transform", "loop"))
    first = ("loopstart", "in")

    assert _found(_graph(_step("start", "start"), loop, *inside, links=(("start", "loop"), first))) == []
    assert _found(_graph(_step("start", "start"), loop, *inside, links=(first,))) == [
        (FolderIssueCode.STEP_UNREACHABLE, "loop")
    ]
    assert _found(_graph(_step("start", "start"), loop, *inside, links=(("start", "loop"),))) == [
        (FolderIssueCode.STEP_UNREACHABLE, "in")
    ]


def test_a_connection_out_of_a_container_leads_nowhere() -> None:
    loop = _step("loop", {"type": "loop", "start_node_id": "loopstart"})
    inside = _step("loopstart", "loop-start", "loop")
    links = (("start", "loop"), ("loopstart", "after"))

    assert _found(_graph(_step("start", "start"), loop, inside, _step("after", "end"), links=links)) == [
        (FolderIssueCode.STEP_UNREACHABLE, "after")
    ]


def test_an_app_without_an_entry_is_reported_once() -> None:
    assert _found(_graph(_step("a", "end"), _step("b", "end"))) == [(FolderIssueCode.STEP_UNREACHABLE, None)]


def test_a_read_of_an_output_the_step_does_not_have_is_reported() -> None:
    def end(name: str) -> dict[str, object]:
        return _step(
            "end", {"type": "end", "outputs": [{"variable": "x", "value_selector": ["ask", *name.split(".")]}]}
        )

    ask = _step(
        "ask",
        {
            "type": "llm",
            "model": {"provider": "p", "name": "m", "mode": "chat"},
            "prompt_template": [],
            "context": {"enabled": False},
        },
    )
    links = (("start", "ask"), ("ask", "end"))

    assert _found(_graph(_step("start", "start"), ask, end("text"), links=links)) == []
    assert _found(_graph(_step("start", "start"), ask, end("structured_output.title"), links=links)) == [
        (FolderIssueCode.OUTPUT_MISSING, "end")
    ]
    assert _found(_graph(_step("start", "start"), ask, end("output"), links=links)) == [
        (FolderIssueCode.OUTPUT_UNKNOWN, "end")
    ]


def test_a_read_of_a_step_that_is_gone_is_reported_once() -> None:
    end = _step("end", {"type": "end", "outputs": [{"variable": "x", "value_selector": ["gone", "text"]}]})
    variable = {"variable": "a", "value_selector": ["gone", "text"]}
    template = {"type": "template-transform", "template": "", "variables": [variable]}
    links = (("start", "a"), ("a", "end"))

    found = _found(_graph(_step("start", "start"), _step("a", template), end, links=links))

    assert found == [(FolderIssueCode.OUTPUT_MISSING, "end")]


def test_only_knowledge_bases_the_caller_cannot_use_are_reported() -> None:
    search = _step(
        "search",
        {
            "type": "knowledge-retrieval",
            "dataset_ids": ["mine", "theirs"],
            "retrieval_mode": "multiple",
            "query_variable_selector": [],
        },
    )
    lookups = _Lookups(knowledge=("mine",))

    found = _found(_graph(_step("start", "start"), search, links=(("start", "search"),)), lookups=lookups)

    assert found == [(FolderIssueCode.KNOWLEDGE_BASE_UNUSABLE, "search")]
    assert lookups.asked == [{"mine", "theirs"}]


def _with_tool(step_id: str, **data: object) -> dict[str, object]:
    return _graph(_step("start", "start"), _step(step_id, {**_SEARCH, **data}), links=(("start", step_id),))


def test_an_account_is_lost_when_its_step_is_renamed_or_calls_another_tool() -> None:
    shown = _with_tool("search")
    lookups = _Lookups(
        accounts={"search": StepAccount(name="Work", short_id="a041330f", identity=step_identity(_SEARCH))}
    )

    assert _found(_with_tool("search", tool_name="images"), shown=shown, lookups=lookups) == []
    assert _found(_with_tool("find"), shown=shown, lookups=lookups) == [(FolderIssueCode.ACCOUNT_LOST, "find")]
    assert _found(_with_tool("search", provider_id="bing"), shown=shown, lookups=lookups) == [
        (FolderIssueCode.ACCOUNT_LOST, "search")
    ]
    assert _found(_with_tool("find", credential_id="c-1"), shown=shown, lookups=lookups) == []


def test_an_account_is_lost_when_the_step_signs_in_another_way() -> None:
    lookups = _Lookups(
        accounts={"search": StepAccount(name="Work", short_id="a041330f", identity=step_identity(_SEARCH))}
    )

    found = _found(_with_tool("search", credential_source="end_user"), shown=_with_tool("search"), lookups=lookups)

    assert found == [(FolderIssueCode.ACCOUNT_LOST, "search")]


def _call(*, key: str = "", url: str = "https://api.example.com/v1", headers: str = "") -> dict[str, object]:
    return {
        "type": "http-request",
        "method": "get",
        "url": url,
        "headers": headers,
        "params": "",
        "timeout": {},
        "authorization": {"type": "api-key", "config": {"type": "bearer", "api_key": key}},
    }


def _calling(call: dict[str, object]) -> dict[str, object]:
    return _graph(_step("start", "start"), _step("call", call), links=(("start", "call"),))


def test_a_blank_key_is_missing_unless_the_save_puts_it_back() -> None:
    saved = typed_key(_call(key="typed"))
    assert saved is not None
    lookups = _Lookups(typed_keys={"call": saved})

    assert _found(_calling(_call())) == [(FolderIssueCode.KEY_MISSING, "call")]
    assert _found(_calling(_call(url="https://api.example.com/v2")), lookups=lookups) == []
    assert _found(_calling(_call(url="https://other.example.com/v1")), lookups=lookups) == [
        (FolderIssueCode.KEY_MISSING, "call")
    ]
    assert _found(_calling(_call(key="{{#env.KEY#}}"))) == []


def test_only_a_credential_typed_into_a_header_is_warned_about() -> None:
    def found(headers: str) -> list[tuple[str, str | None]]:
        return _found(_calling(_call(key="{{#env.KEY#}}", headers=headers)))

    assert found("X-Api-Key: typed") == [(FolderIssueCode.SECRET_VISIBLE, "call")]
    assert found("Authorization: Bearer {{#env.KEY#}}\nAccept: text/plain") == []


def test_a_removed_step_takes_its_account_with_it_silently() -> None:
    lookups = _Lookups(
        accounts={"search": StepAccount(name="Work", short_id="a041330f", identity=step_identity(_SEARCH))}
    )

    assert _found(_graph(_step("start", "start")), shown=_with_tool("search"), lookups=lookups) == []


def test_a_step_that_cannot_be_read_is_present_but_not_looked_into() -> None:
    code = _step("run", {"type": "code", "outputs": 1})
    end = _step("end", {"type": "end", "outputs": [{"variable": "x", "value_selector": ["run", "answer"]}]})

    assert _found(_graph(_step("start", "start"), code, end, links=(("start", "run"), ("run", "end")))) == []
