import io
import json
import zipfile
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field

import pytest
import yaml

from domain.app_folder.comparison import ChangeKind, FolderChange
from domain.app_folder.document import APP_FILE, FolderProblem
from domain.app_folder.steps import ToolDefaults
from domain.workflow.http_keys import TypedKey, typed_key, without_typed_key
from machinery.context import RequestContext
from models.model import AppMode
from services.agent.roster_package_entities import RosterAgentPackageExport
from services.app.console_service import ConsoleAppNotFoundError
from services.app.package_folder import FolderRefusedError, dump_yaml
from services.app.package_folder_issues import FolderIssue, FolderIssueCode
from services.app.package_folder_references import FolderReferences, LinkedAgents, SearchedKnowledge
from services.app.package_folder_rules import SavedSignIns, StepAccount
from services.app.package_folder_service import (
    AppPackageFolderService,
    FolderCheck,
    FolderImport,
    FolderLimits,
    FolderNotExportableError,
    PackageSave,
)
from services.app.workflow_folder import StepToolDefaults, StepTools, WorkflowFolder
from services.app_in_place import SavedApp
from services.app_package_service import AppPackageService
from services.entities.app_entities import AppExportOptions
from services.errors.app import DraftChangedError
from services.workflow.dsl_import import DslNotCheckableError
from services.workflow.graph_check import GraphIssue, GraphReport, IssueCode, IssueSeverity, inspect_graph
from services.workflow.kept_values import step_identity
from services.workflow.step_schema import NodeStepSchema
from tests.helpers.unit.services.app_folders import (
    complete_folder,
    folder_changes,
    folder_of_package,
    package_of_folder,
    unconnected_agent_settings,
    unpacked_folder,
    with_complete_jobs,
    with_hidden_agent_settings,
)
from tests.helpers.unit.services.roster_agents import RosterAgentsInMemory, make_roster_agent_summary

_CONTEXT = RequestContext("request-1", None, "account-1", "workspace-1")
_APP_ID = "app-1"
_SKILL_MD = b"---\nname: research\ndescription: Look things up\n---\nSearch first.\n"


def _app_yaml(*, title: str = "Helper", soul: dict[str, object] | None = None) -> bytes:
    return dump_yaml(
        {
            "app": {"mode": "workflow", "name": "Support", "icon": "robot", "icon_type": "emoji"},
            "kind": "app",
            "version": "0.7.0",
            "workflow": {
                "graph": {
                    "nodes": [
                        {"id": "start", "data": {"type": "start", "title": "Start", "variables": []}},
                        {
                            "id": "step-1",
                            "data": {
                                "type": "agent",
                                "version": "2",
                                "agent_node_kind": "dify_agent",
                                "title": title,
                                "agent_binding": {"binding_type": "inline_agent", "package_ref": "helper"},
                            },
                        },
                    ],
                    "edges": [{"source": "start", "target": "step-1"}],
                }
            },
            "agent_packages": {
                "helper": {
                    "metadata": {"name": "Helper"},
                    "soul": soul or {"schema_version": 1, "config_skills": [{"name": "research"}], "config_files": []},
                }
            },
        }
    )


def _folder(*, title: str = "Helper", soul: dict[str, object] | None = None) -> dict[str, bytes]:
    return {APP_FILE: _app_yaml(title=title, soul=soul), "agents/helper/skills/research/SKILL.md": _SKILL_MD}


@dataclass
class _Exports:
    """The app's package, built from ``folder``; ``missing`` answers as an app outside the workspace does.

    ``later`` holds what other people save while a save runs, one draft per ``land_another_save``.
    """

    folder: dict[str, bytes]
    missing: bool = False
    later: list[dict[str, bytes]] = field(default_factory=list)
    saves_seen: int = 0
    options: list[AppExportOptions] = field(default_factory=list)

    def export_app_package(
        self, context: RequestContext, app_id: str, options: AppExportOptions
    ) -> RosterAgentPackageExport:
        assert (context, app_id) == (_CONTEXT, _APP_ID)
        if self.missing:
            raise ConsoleAppNotFoundError()
        self.options.append(options)
        package = package_of_folder(self.folder).package
        return RosterAgentPackageExport(
            archive=io.BytesIO(package), filename="support.ifpkg", size=len(package), kept_token=self.token
        )

    @property
    def token(self) -> str:
        return f"draft-{self.saves_seen}"

    def land_another_save(self) -> None:
        self.saves_seen += 1
        if self.later:
            self.folder = self.later.pop(0)


@dataclass
class _GraphCheck:
    """Answers with ``issues``, or refuses with ``unreadable``; records each DSL it was given."""

    issues: list[GraphIssue] = field(default_factory=list)
    unreadable: str | None = None
    checked: list[str] = field(default_factory=list)

    def inspect(self, context: RequestContext, yaml_content: str, app_id: str | None) -> GraphReport:
        assert (context, app_id) == (_CONTEXT, _APP_ID)
        self.checked.append(yaml_content)
        if self.unreadable is not None:
            raise DslNotCheckableError(self.unreadable)
        graph = yaml.safe_load(yaml_content)["workflow"]["graph"]
        return GraphReport(self.issues, inspect_graph(graph, mode=AppMode.WORKFLOW).view)


@dataclass
class _Saves:
    """Records each package it was given; answers with ``result``.

    For each of the first ``conflicts`` calls another save lands in ``app`` first, so the draft is no longer the one
    the package was made from.
    """

    result: PackageSave = field(default_factory=lambda: PackageSave(error=None, warnings=()))
    conflicts: int = 0
    app: _Exports | None = None
    saved: list[bytes] = field(default_factory=list)

    def save_app_package(self, context: RequestContext, app_id: str, package: bytes, *, kept_token: str) -> PackageSave:
        assert (context, app_id) == (_CONTEXT, _APP_ID)
        assert self.app is not None
        self.saved.append(package)
        if len(self.saved) <= self.conflicts:
            self.app.land_another_save()
        if kept_token != self.app.token:
            raise DraftChangedError()
        return self.result


class _Tools:
    """Every tool has one setting, ``depth``, with a default."""

    def defaults(self, context: RequestContext) -> StepToolDefaults:
        assert context == _CONTEXT
        return _Defaults({"tool_configurations": {"depth": "basic"}})


@dataclass
class _Defaults:
    answer: ToolDefaults
    down: bool = False
    asked: set[str] = field(default_factory=set)

    @property
    def unavailable(self) -> Collection[str]:
        return self.asked if self.down else ()

    def of(self, data: Mapping[str, object]) -> ToolDefaults:
        self.asked.add(str(data.get("provider_type")))
        return self.answer


@dataclass
class _SignIns:
    typed_keys: Mapping[str, TypedKey] = field(default_factory=dict)
    accounts: Mapping[str, StepAccount] = field(default_factory=dict)

    def saved(self, context: RequestContext, app_id: str) -> SavedSignIns:
        assert (context, app_id) == (_CONTEXT, _APP_ID)
        return SavedSignIns(accounts=self.accounts, typed_keys=self.typed_keys)


class _KnowledgeBases:
    def usable(self, context: RequestContext, references: Collection[str]) -> Mapping[str, str]:
        assert context == _CONTEXT
        assert references
        return {}


_DESK = make_roster_agent_summary(agent_id="agent-1", app_id="11111111-1111-4111-8111-111111111111", name="Desk")
_TRAVEL = make_roster_agent_summary(agent_id="agent-2", app_id="22222222-2222-4222-8222-222222222222", name="Travel")


@dataclass
class _Plugins:
    """The workspace has every plugin except ``absent``; None when it cannot be asked."""

    absent: Collection[str] | None = ()

    def ships(self, tool_provider: str) -> bool:
        return tool_provider == "time"

    def missing(self, context: RequestContext, plugin_ids: Collection[str]) -> Collection[str] | None:
        assert context == _CONTEXT
        assert plugin_ids
        return None if self.absent is None else [plugin_id for plugin_id in plugin_ids if plugin_id in self.absent]


class _Models:
    """The workspace has every model but ``gone``."""

    def problem(self, context: RequestContext, *, provider: str, model: str) -> str | None:
        assert context == _CONTEXT
        return f"Model {model} of {provider} is not available" if model == "gone" else None


@dataclass
class _OpenEditors:
    told: list[str] = field(default_factory=list)

    def draft_imported(self, app_id: str) -> None:
        self.told.append(app_id)


_LIMITS = FolderLimits(max_entries=100, max_bytes=1024 * 1024)


def _service(
    exports: _Exports,
    graph: _GraphCheck | None = None,
    *,
    limits: FolderLimits = _LIMITS,
    saves: _Saves | None = None,
    tools: StepTools | None = None,
    sign_ins: _SignIns | None = None,
    plugins: _Plugins | None = None,
    open_editors: _OpenEditors | None = None,
) -> AppPackageFolderService:
    saves = saves or _Saves()
    saves.app = exports
    kind = WorkflowFolder(
        packages=exports,
        validator=AppPackageService(),
        saves=saves,
        graph=graph or _GraphCheck(),
        tools=tools or _Tools(),
        schema=NodeStepSchema(),
        sign_ins=sign_ins or _SignIns(),
        references=FolderReferences(
            LinkedAgents(agents=RosterAgentsInMemory([_DESK, _TRAVEL])),
            SearchedKnowledge(knowledge_bases=_KnowledgeBases()),
        ),
        plugins=plugins or _Plugins(),
        models=_Models(),
        open_editors=open_editors or _OpenEditors(),
    )
    return AppPackageFolderService(kind=kind, limits=limits)


def _check(sent: dict[str, bytes], *, graph: _GraphCheck | None = None) -> FolderCheck:
    return _service(_Exports(folder=_folder()), graph).check_folder(_CONTEXT, _APP_ID, sent)


def test_export_gives_the_drafts_folder_zipped() -> None:
    exports = _Exports(folder=_folder())

    exported = _service(exports).export_folder(_CONTEXT, _APP_ID)

    assert exported.filename == "support.zip"
    with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
        assert sorted(archive.namelist()) == ["agents/helper/skills/research/SKILL.md", APP_FILE]
        assert yaml.safe_load(archive.read(APP_FILE)) == yaml.safe_load(_app_yaml())


def test_export_keeps_roster_links_and_schedules_and_leaves_called_workflows_as_references() -> None:
    exports = _Exports(folder=_folder())

    _service(exports).export_folder(_CONTEXT, _APP_ID)

    assert exports.options == [
        AppExportOptions(format="ifpkg", preserve_agent_bindings=True, bundle_workflow_tools=False, for_editing=True)
    ]


@pytest.mark.parametrize(
    "call",
    [
        pytest.param(lambda service: service.export_folder(_CONTEXT, _APP_ID), id="export"),
        pytest.param(lambda service: service.check_folder(_CONTEXT, _APP_ID, _folder()), id="check"),
    ],
)
def test_an_app_outside_the_workspace_is_not_found(call: object) -> None:
    service = _service(_Exports(folder=_folder(), missing=True))
    assert callable(call)

    with pytest.raises(ConsoleAppNotFoundError):
        call(service)


def test_checking_the_folder_as_exported_finds_nothing_to_save() -> None:
    graph = _GraphCheck()

    result = _check(_folder(), graph=graph)

    assert result == FolderCheck(changes=[], issues=[])
    assert result.valid
    assert graph.checked == [_app_yaml().decode()]


def test_check_lists_what_saving_would_change() -> None:
    sent = _folder(title="Refund helper")
    sent["agents/helper/skills/research/scripts/run.py"] = b"print('search')\n"

    result = _check(sent)

    assert result.changes == [
        FolderChange(ChangeKind.CHANGED, "step Refund helper"),
        FolderChange(ChangeKind.ADDED, "agents/helper/skills/research/scripts/run.py"),
    ]
    assert result.valid


def _helper_soul(folder: Mapping[str, bytes]) -> dict[str, object]:
    return yaml.safe_load(folder[APP_FILE])["agent_packages"]["helper"]["soul"]


def _soul_with(*cli_tools: dict[str, object]) -> dict[str, object]:
    return {
        "schema_version": 1,
        "config_skills": [{"name": "research"}],
        "config_files": [],
        "config_note": "Keep it short",
        "tools": {"cli_tools": list(cli_tools)},
    }


_APPROVED: dict[str, object] = {"id": "cli-1", "name": "search", "command": "rg", "approved": True, "added_later": "x"}
_SHOWN: dict[str, object] = {"id": "cli-1", "name": "search", "command": "rg"}


def test_an_agents_hidden_settings_are_left_out_of_the_folder_and_kept_by_a_save() -> None:
    app = _Exports(folder=_folder(soul=_soul_with(_APPROVED)))
    saves = _Saves()
    service = _service(app, saves=saves)
    with zipfile.ZipFile(io.BytesIO(service.export_folder(_CONTEXT, _APP_ID).content)) as archive:
        sent = {name: archive.read(name) for name in archive.namelist()}
    assert _helper_soul(sent)["tools"] == {"cli_tools": [_SHOWN]}
    assert service.check_folder(_CONTEXT, _APP_ID, sent) == FolderCheck(changes=[], issues=[])

    # Without the id, the note and the command, which are all kept.
    renamed = _soul_with({"name": "search", "description": "Finds text"})
    del renamed["config_note"]
    result = service.import_folder(_CONTEXT, _APP_ID, _folder(soul=renamed))

    assert (result.saved, result.check.issues) == (True, [])
    [saved] = saves.saved
    soul = _helper_soul(unpacked_folder(saved))
    assert soul["config_note"] == "Keep it short"
    assert soul["tools"] == {"cli_tools": [{**_APPROVED, "description": "Finds text"}]}


def test_a_tool_with_another_command_is_saved_without_the_approval_and_the_check_says_so() -> None:
    saves = _Saves()
    service = _service(_Exports(folder=_folder(soul=_soul_with(_APPROVED))), saves=saves)

    result = service.import_folder(
        _CONTEXT, _APP_ID, _folder(soul=_soul_with({"name": "search", "command": "rm"}, {"name": "new"}))
    )

    assert result.saved
    assert [issue.code for issue in result.check.issues] == [FolderIssueCode.NEEDS_CONNECTING]
    assert "tools.cli_tools[0], tools.cli_tools[1]" in result.check.issues[0].message
    [changed, new] = yaml.safe_load(unpacked_folder(saves.saved[0])[APP_FILE])["agent_packages"]["helper"]["soul"][
        "tools"
    ]["cli_tools"]
    assert changed == {"id": "cli-1", "name": "search", "command": "rm"}
    assert new["id"] not in {None, "", "cli-1"}


def test_a_folder_that_sets_an_approval_is_refused_and_names_it() -> None:
    saves = _Saves()
    service = _service(_Exports(folder=_folder(soul=_soul_with(_SHOWN))), saves=saves)

    result = service.import_folder(_CONTEXT, _APP_ID, _folder(soul=_soul_with(_APPROVED)))

    assert (result.saved, saves.saved) == (False, [])
    assert [
        setting
        for setting in ("approved", "added_later")
        if not any(f"tools.cli_tools[0].{setting} cannot be set" in issue.message for issue in result.check.issues)
    ] == []


def test_an_agent_left_as_it_was_saved_before_tools_had_ids_is_no_change() -> None:
    folder = _folder(soul=_soul_with({"name": "search", "command": "rg"}))

    assert _service(_Exports(folder=folder)).check_folder(_CONTEXT, _APP_ID, folder).changes == []


def test_check_reports_graph_issues_against_app_yaml() -> None:
    warning = GraphIssue(IssueCode.RESOURCE_UNAVAILABLE, "No account is connected", node_id="step-1", loc=("data",))

    result = _check(_folder(), graph=_GraphCheck(issues=[warning]))

    assert result.issues == [
        FolderIssue(IssueCode.RESOURCE_UNAVAILABLE, "No account is connected", APP_FILE, "step-1", ("data",))
    ]
    assert [issue.severity for issue in result.issues] == [IssueSeverity.WARNING]
    assert result.valid


def test_check_reports_folder_problems_and_still_checks_the_graph() -> None:
    sent = _folder()
    sent["notes.md"] = b"todo"
    graph = _GraphCheck()

    result = _check(sent, graph=graph)

    assert result.issues == [FolderIssue(FolderIssueCode.FOLDER_INVALID, "is not part of an App folder", "notes.md")]
    assert result.changes == [FolderChange(ChangeKind.ADDED, "notes.md")]
    assert not result.valid
    assert len(graph.checked) == 1


def test_an_unreadable_app_yaml_is_the_only_issue() -> None:
    graph = _GraphCheck()

    result = _check({**_folder(), APP_FILE: b"app: ["}, graph=graph)

    assert [(issue.code, issue.path) for issue in result.issues] == [(FolderIssueCode.FOLDER_INVALID, APP_FILE)]
    assert result.changes == []
    assert graph.checked == []


def test_a_dsl_the_graph_check_cannot_read_is_an_error_on_app_yaml() -> None:
    result = _check(_folder(), graph=_GraphCheck(unreadable="Only workflow or advanced-chat DSLs can be checked"))

    assert result.issues == [
        FolderIssue(FolderIssueCode.APP_UNREADABLE, "Only workflow or advanced-chat DSLs can be checked", APP_FILE)
    ]
    assert not result.valid


def test_a_broken_skill_is_reported_at_its_folder() -> None:
    sent = {**_folder(), "agents/helper/skills/research/SKILL.md": b"no frontmatter here\n"}

    result = _check(sent)

    assert [(issue.code, issue.path) for issue in result.issues] == [
        (FolderIssueCode.SKILL_INVALID, "agents/helper/skills/research")
    ]
    assert not result.valid


def test_a_package_the_reader_refuses_is_one_error_for_the_whole_package() -> None:
    sent = _folder(soul={"schema_version": 2, "config_skills": [{"name": "research"}], "config_files": []})

    result = _check(sent)

    assert result.issues == [
        FolderIssue(
            FolderIssueCode.PACKAGE_INVALID,
            "App package Agent reference is invalid: unsupported Agent Soul schema version",
            None,
        )
    ]


@pytest.mark.parametrize(
    ("limits", "message"),
    [
        pytest.param(
            FolderLimits(max_entries=1, max_bytes=1024 * 1024),
            "the folder would have 2 files; the limit is 1",
            id="files",
        ),
        pytest.param(FolderLimits(max_entries=100, max_bytes=10), "the limit is 10", id="bytes"),
    ],
)
def test_export_refuses_a_folder_check_could_not_take_back(limits: FolderLimits, message: str) -> None:
    with pytest.raises(FolderNotExportableError) as caught:
        _service(_Exports(folder=_folder()), limits=limits).export_folder(_CONTEXT, _APP_ID)

    [problem] = caught.value.problems
    assert problem.path == APP_FILE
    assert message in problem.message


def test_values_packing_fills_in_are_no_change() -> None:
    current = {**_folder(), "agents/helper/files/guide.txt": b"Returns within 30 days.\n"}
    soul: dict[str, object] = {
        "schema_version": 1,
        "config_skills": [{"name": "research"}],
        "config_files": [{"name": "guide.txt"}],
    }
    current[APP_FILE] = _app_yaml(soul=soul)
    explicit: dict[str, object] = {
        **soul,
        "config_files": [{"name": "guide.txt", "file_kind": "upload_file", "mime_type": "text/plain"}],
    }

    result = _service(_Exports(folder=current)).check_folder(
        _CONTEXT, _APP_ID, {**current, APP_FILE: _app_yaml(soul=explicit)}
    )

    assert result == FolderCheck(changes=[], issues=[])


def test_check_runs_the_imports_resource_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("services.agent.package_resource.file_size_limit", lambda **_: 4)
    current = {**_folder(), "agents/helper/files/guide.txt": b"Returns within 30 days.\n"}
    current[APP_FILE] = _app_yaml(
        soul={"schema_version": 1, "config_skills": [{"name": "research"}], "config_files": [{"name": "guide.txt"}]}
    )

    result = _service(_Exports(folder=_folder())).check_folder(_CONTEXT, _APP_ID, current)

    assert [issue.code for issue in result.issues] == [FolderIssueCode.PACKAGE_INVALID]
    assert "exceeds its file size limit" in result.issues[0].message


def test_check_reports_changes_the_folder_may_not_make() -> None:
    sent = {**_folder(), "agents/helper/workspace_skills/house-style/SKILL.md": _SKILL_MD}

    result = _check(sent)

    assert (
        FolderIssue.of_problem(
            FolderProblem(
                "agents/helper/workspace_skills/house-style",
                "shared skills are read only here; change them with import.skill",
            )
        )
        in result.issues
    )
    assert not result.valid


def _import(sent: dict[str, bytes], saves: _Saves, *, graph: _GraphCheck | None = None) -> FolderImport:
    return _service(_Exports(folder=_folder()), graph, saves=saves).import_folder(_CONTEXT, _APP_ID, sent)


def test_import_saves_a_valid_changed_folder_as_its_package() -> None:
    saves = _Saves()
    sent = _folder(title="Refund helper")

    result = _import(sent, saves)

    assert result == FolderImport(
        check=FolderCheck(changes=[FolderChange(ChangeKind.CHANGED, "step Refund helper")], issues=[]), saved=True
    )
    assert saves.saved == [package_of_folder(with_complete_jobs(complete_folder(sent, _folder()))).package]


def _linked_app(*, filled: bool, title: str = "Order in") -> dict[str, bytes]:
    """An app a webhook starts, as export shows it, or as an agent keeps it: without what Dify manages."""
    hook = {"webhook_url": "", "webhook_debug_url": ""} if filled else {}
    place = {"type": "custom", "position": {"x": 700.0, "y": 90.0}} if filled else {}
    link = {"id": "e-1", "type": "custom", "sourceHandle": "source", "targetHandle": "target"} if filled else {}
    app = yaml.safe_load(_app_yaml())
    app["workflow"]["graph"] = {
        "nodes": [
            {"id": "hook", "data": {"type": "trigger-webhook", "title": title, **hook}, **place},
            {**app["workflow"]["graph"]["nodes"][1], **place},
        ],
        "edges": [{"source": "hook", "target": "step-1", **link}],
    }
    return {**_folder(), APP_FILE: dump_yaml(app)}


def test_a_folder_without_what_dify_manages_is_no_change() -> None:
    service = _service(_Exports(folder=_linked_app(filled=True)))

    assert service.check_folder(_CONTEXT, _APP_ID, _linked_app(filled=False)).changes == []


def test_only_the_agents_own_edit_is_a_change_and_the_check_sees_the_filled_app() -> None:
    graph = _GraphCheck()
    service = _service(_Exports(folder=_linked_app(filled=True)), graph)

    result = service.check_folder(_CONTEXT, _APP_ID, _linked_app(filled=False, title="New order"))

    assert result.changes == [FolderChange(ChangeKind.CHANGED, "step New order")]
    [hook, _] = yaml.safe_load(graph.checked[0])["workflow"]["graph"]["nodes"]
    assert hook["position"] == {"x": 700.0, "y": 90.0}


def test_a_folder_that_leaves_out_an_address_does_not_lose_the_saved_one() -> None:
    shown = yaml.safe_load(_linked_app(filled=True)[APP_FILE])["workflow"]
    stored = yaml.safe_load(_linked_app(filled=True)[APP_FILE])["workflow"]
    stored["graph"]["nodes"][0]["data"]["webhook_url"] = "https://dify.test/hook/1"

    sent = complete_folder(_linked_app(filled=False, title="New order"), _linked_app(filled=True))
    saved = SavedApp(saved_workflow=stored, shown_app={"workflow": shown}, agents={}, jobs={}, token="t").workflow(
        yaml.safe_load(sent[APP_FILE])
    )

    hook = saved["graph"]["nodes"][0]["data"]
    assert (hook["title"], hook["webhook_url"]) == ("New order", "https://dify.test/hook/1")


@pytest.mark.parametrize(
    ("sent", "graph"),
    [
        pytest.param(_folder(), None, id="nothing changed"),
        pytest.param({**_folder(title="Refund helper"), "notes.md": b"todo"}, None, id="folder problem"),
        pytest.param(
            _folder(title="Refund helper"),
            _GraphCheck(issues=[GraphIssue(IssueCode.GRAPH_INVALID, "graph.nodes must be a list")]),
            id="not a graph",
        ),
        pytest.param(
            _folder(title="Refund helper"),
            _GraphCheck(issues=[GraphIssue(IssueCode.MODE_INCOMPATIBLE, "A workflow app can't hold an answer node")]),
            id="step type the app cannot hold",
        ),
    ],
)
def test_import_saves_nothing_without_changes_or_when_not_savable(
    sent: dict[str, bytes], graph: _GraphCheck | None
) -> None:
    saves = _Saves()

    result = _import(sent, saves, graph=graph)

    assert result.saved is False
    assert saves.saved == []


@pytest.mark.parametrize("code", sorted(set(IssueCode) - {IssueCode.GRAPH_INVALID, IssueCode.MODE_INCOMPATIBLE}))
def test_an_unfinished_app_is_saved_and_its_problems_reported(code: IssueCode) -> None:
    saves = _Saves()
    graph = _GraphCheck(issues=[GraphIssue(code, "Unfinished", "llm")])

    result = _import(_folder(title="Refund helper"), saves, graph=graph)

    assert result.saved is True
    assert [issue.code for issue in result.check.issues] == [code]
    assert result.check.valid is (code.severity is IssueSeverity.WARNING)


def test_a_failed_save_is_an_error_and_what_the_save_left_to_do_is_a_warning() -> None:
    left_to_do = FolderIssue(FolderIssueCode.NEEDS_CONNECTING, "Agent tool 'post' requires authorization.", APP_FILE)
    failed = _import(
        _folder(title="Refund helper"),
        _Saves(result=PackageSave(error="Skill 'research' can't be read", warnings=())),
    )
    saved = _import(_folder(title="Refund helper"), _Saves(result=PackageSave(error=None, warnings=(left_to_do,))))

    assert failed.saved is False
    assert failed.check.issues == [FolderIssue(FolderIssueCode.SAVE_FAILED, "Skill 'research' can't be read", None)]
    assert failed.check.valid is False
    assert saved.saved is True
    assert saved.check.issues == [left_to_do]
    assert saved.check.valid is True


def test_a_save_another_save_overtook_is_tried_again() -> None:
    saves = _Saves(conflicts=2)

    result = _import(_folder(title="Refund helper"), saves)

    assert result.saved is True
    assert len(saves.saved) == 3


def test_a_save_another_save_overtook_keeps_what_the_other_one_changed() -> None:
    theirs = _linked_app(filled=True)
    moved = yaml.safe_load(theirs[APP_FILE])
    moved["workflow"]["graph"]["nodes"][0]["position"] = {"x": 5.0, "y": 6.0}
    exports = _Exports(folder=theirs, later=[{**theirs, APP_FILE: dump_yaml(moved)}])
    saves = _Saves(conflicts=1)

    result = _service(exports, saves=saves).import_folder(_CONTEXT, _APP_ID, _linked_app(filled=False, title="New"))

    assert result.saved is True
    first, second = (yaml.safe_load(folder_of_package(package)[APP_FILE]) for package in saves.saved)
    places = [app["workflow"]["graph"]["nodes"][0]["position"] for app in (first, second)]
    assert places == [{"x": 700.0, "y": 90.0}, {"x": 5.0, "y": 6.0}]


def test_a_saved_folder_tells_the_open_pages_and_an_unchanged_one_does_not() -> None:
    editors = _OpenEditors()
    service = _service(_Exports(folder=_folder()), open_editors=editors)

    service.check_folder(_CONTEXT, _APP_ID, _folder(title="Refund helper"))
    service.import_folder(_CONTEXT, _APP_ID, _folder())
    assert editors.told == []

    service.import_folder(_CONTEXT, _APP_ID, _folder(title="Refund helper"))
    assert editors.told == [_APP_ID]


def test_a_save_overtaken_every_time_gives_up() -> None:
    saves = _Saves(conflicts=3)

    with pytest.raises(DraftChangedError):
        _import(_folder(title="Refund helper"), saves)
    assert len(saves.saved) == 3


def test_a_problem_in_the_steps_is_reported_and_saved_like_an_unfinished_draft() -> None:
    app = yaml.safe_load(_app_yaml())
    search = {"type": "knowledge-retrieval", "title": "Search", "dataset_ids": ["kb-9"], "retrieval_mode": "multiple"}
    app["workflow"]["graph"] = {
        "nodes": [
            {"id": "start", "data": {"type": "start", "title": "Start", "variables": []}},
            {"id": "search", "data": {**search, "query_variable_selector": ["start", "question"]}},
            app["workflow"]["graph"]["nodes"][1],
        ],
        "edges": [{"source": "start", "target": "search"}],
    }
    saves = _Saves()

    result = _import({**_folder(), APP_FILE: dump_yaml(app)}, saves)

    assert [(issue.code, issue.node_id) for issue in result.check.issues] == [
        (FolderIssueCode.KNOWLEDGE_BASE_UNUSABLE, "search"),
        (FolderIssueCode.STEP_UNREACHABLE, "step-1"),
        (FolderIssueCode.OUTPUT_MISSING, "search"),
    ]
    assert not result.check.valid
    assert result.saved


def _with_tool_step() -> dict[str, bytes]:
    app = yaml.safe_load(_app_yaml())
    tool = {"type": "tool", "title": "Search", "provider_type": "builtin", "provider_id": "google", "tool_name": "find"}
    app["workflow"]["graph"]["nodes"].append({"id": "search", "data": tool})
    return {**_folder(), APP_FILE: dump_yaml(app)}


def _checked_step(graph: _GraphCheck, node_id: str) -> dict[str, object]:
    nodes = yaml.safe_load(graph.checked[0])["workflow"]["graph"]["nodes"]
    return next(node["data"] for node in nodes if node["id"] == node_id)


def test_a_new_tool_step_is_checked_with_the_tools_own_settings() -> None:
    graph = _GraphCheck()

    _check(_with_tool_step(), graph=graph)

    assert _checked_step(graph, "search")["tool_configurations"] == {"depth": {"type": "constant", "value": "basic"}}


@dataclass
class _ToolsDown:
    asked: set[str] = field(default_factory=set)

    def defaults(self, context: RequestContext) -> StepToolDefaults:
        assert context == _CONTEXT
        return _Defaults({}, down=True, asked=self.asked)


def test_tools_that_cannot_be_listed_are_a_warning_and_the_rest_is_still_filled() -> None:
    graph = _GraphCheck()

    check = _service(_Exports(folder=_folder()), graph, tools=_ToolsDown()).check_folder(
        _CONTEXT, _APP_ID, _with_tool_step()
    )

    [issue] = [issue for issue in check.issues if issue.code == FolderIssueCode.TOOL_DEFAULTS_UNKNOWN]
    assert (issue.severity, issue.stops_save) == (IssueSeverity.WARNING, False)
    assert _checked_step(graph, "search")["tool_node_version"] == "2"


@pytest.mark.parametrize(
    ("edit", "asked"),
    [
        pytest.param({}, set[str](), id="unchanged"),
        pytest.param({"title": "Find"}, {"builtin"}, id="title changed, tool left out"),
    ],
)
def test_only_the_provider_of_a_changed_tool_step_is_asked(edit: dict[str, object], asked: set[str]) -> None:
    saved = yaml.safe_load(_with_tool_step()[APP_FILE])
    saved["workflow"]["graph"]["nodes"][-1]["data"] |= {"tool_node_version": "2", "tool_configurations": {}}
    exports = _Exports(folder={**_folder(), APP_FILE: dump_yaml(saved)})
    tools = _ToolsDown()
    exported = folder_of_package(package_of_folder(exports.folder).package)
    sent = yaml.safe_load(exported[APP_FILE])
    if edit:
        sent["workflow"]["graph"]["nodes"][-1]["data"] = edit

    check = _service(exports, tools=tools).check_folder(_CONTEXT, _APP_ID, {**exported, APP_FILE: dump_yaml(sent)})

    assert tools.asked == asked
    warned = FolderIssueCode.TOOL_DEFAULTS_UNKNOWN in {issue.code for issue in check.issues}
    assert warned is bool(asked)
    assert [change.subject for change in check.changes] == (["step Find"] if edit else [])


def test_a_changed_step_names_the_settings_it_left_out_and_kept() -> None:
    saved = yaml.safe_load(_app_yaml())
    llm: dict[str, object] = {
        "type": "llm",
        "title": "Ask",
        "model": {"provider": "p", "name": "m", "mode": "chat"},
        "prompt_template": [],
    }
    saved["workflow"]["graph"]["nodes"].append({"id": "ask", "data": {**llm, "model_selector": ["env", "MODEL"]}})
    sent = yaml.safe_load(_app_yaml())
    sent["workflow"]["graph"]["nodes"].append({"id": "ask", "data": {**llm, "title": "Answer"}})
    service = _service(_Exports(folder={**_folder(), APP_FILE: dump_yaml(saved)}))

    check = service.check_folder(_CONTEXT, _APP_ID, {**_folder(), APP_FILE: dump_yaml(sent)})

    [kept] = [issue for issue in check.issues if issue.code == FolderIssueCode.SETTINGS_KEPT]
    assert (kept.node_id, kept.severity, kept.stops_save) == ("ask", IssueSeverity.WARNING, False)
    assert "leaves out model_selector;" in kept.message


@pytest.mark.parametrize("key", ["nodes", "edges"])
def test_a_graph_list_that_is_no_list_is_reported_not_a_crash(key: str) -> None:
    app = yaml.safe_load(_app_yaml())
    app["workflow"]["graph"][key] = 1

    check = _check({**_folder(), APP_FILE: dump_yaml(app)})

    assert not check.savable
    assert check.changes


def test_a_connection_handle_must_be_text() -> None:
    app = yaml.safe_load(_app_yaml())
    app["workflow"]["graph"]["edges"] = [{"source": "start", "target": "start", "sourceHandle": ["x"]}]

    check = _check({**_folder(), APP_FILE: dump_yaml(app)})

    assert not check.savable
    assert "The edge sourceHandle must be a string" in {issue.message for issue in check.issues}


def test_the_canvas_view_is_never_a_change_also_in_a_refused_folder() -> None:
    app = yaml.safe_load(_app_yaml())
    app["workflow"]["graph"] |= {"edges": 1, "viewport": {"x": 9, "y": 9, "zoom": 1}}

    check = _check({**_folder(), APP_FILE: dump_yaml(app)})

    assert not check.savable
    assert "graph viewport" not in {change.subject for change in check.changes}


def test_writing_the_saved_key_back_is_no_change_and_another_key_is_one() -> None:
    def folder(key: str) -> dict[str, bytes]:
        app = yaml.safe_load(_app_yaml())
        app["workflow"]["graph"]["nodes"].append(
            {"id": "call", "data": without_typed_key(_http(key)) if not key else _http(key)}
        )
        return {**_folder(), APP_FILE: dump_yaml(app)}

    saved = typed_key(_http("typed"))
    assert saved is not None
    service = _service(_Exports(folder=folder("")), sign_ins=_SignIns(typed_keys={"call": saved}))
    current = folder_of_package(package_of_folder(folder("")).package)

    def changes(key: str) -> int:
        app = yaml.safe_load(current[APP_FILE])
        app["workflow"]["graph"]["nodes"][-1]["data"]["authorization"]["config"]["api_key"] = key
        return len(service.check_folder(_CONTEXT, _APP_ID, {**current, APP_FILE: dump_yaml(app)}).changes)

    assert changes("typed") == changes("")
    assert changes("another") > changes("")


def _http(key: str) -> dict[str, object]:
    return {
        "type": "http-request",
        "title": "Call",
        "method": "get",
        "url": "https://api.example.com/v1",
        "authorization": {"type": "api-key", "config": {"type": "bearer", "api_key": key}},
    }


def _with_step(step: dict[str, object], *edges: dict[str, object]) -> dict[str, bytes]:
    app = yaml.safe_load(_app_yaml())
    app["workflow"]["graph"]["nodes"].append(step)
    app["workflow"]["graph"]["edges"].extend(edges)
    return {**_folder(), APP_FILE: dump_yaml(app)}


def _answer(**data: object) -> dict[str, object]:
    return {"id": "new", "data": {"type": "template-transform", "title": "New", **data}}


@pytest.mark.parametrize(
    ("sent", "place"),
    [
        pytest.param(_with_step(_answer(type=42)), ("nodes", "new", "data", "type"), id="step type"),
        pytest.param(_with_step(_answer(version=1)), ("nodes", "new", "data", "version"), id="step version"),
        pytest.param(
            _with_step(_answer(type="agent", version="2", agent_node_kind=["x"])),
            ("nodes", "new", "data", "agent_node_kind"),
            id="agent kind",
        ),
        pytest.param(_with_step({**_answer(), "parentId": []}), ("nodes", "new", "parentId"), id="container"),
        pytest.param(_with_step(_answer(), {"source": ["start"], "target": "new"}), ("edges", 1, "source"), id="from"),
        pytest.param(_with_step(_answer(), {"source": "start", "target": 4}), ("edges", 1, "target"), id="to"),
        pytest.param(
            _with_step(_answer(), {"id": [1], "source": "start", "target": "new"}), ("edges", 1, "id"), id="edge id"
        ),
    ],
)
def test_a_part_no_later_step_could_read_stops_the_save_and_names_its_place(
    sent: dict[str, bytes], place: tuple[str | int, ...]
) -> None:
    saves = _Saves()

    result = _import(sent, saves)

    assert [(issue.code, issue.loc) for issue in result.check.issues] == [(IssueCode.GRAPH_INVALID, place)]
    assert (result.saved, saves.saved) == (False, [])


@pytest.mark.parametrize(
    ("step", "message"),
    [
        pytest.param(
            {"id": "hook", "data": {"type": "trigger-webhook", "title": "Hook"}},
            "Start node and trigger nodes cannot coexist in the same workflow",
            id="start and trigger",
        ),
        pytest.param(
            {"id": "hook", "data": {"type": "tool", "title": "Find", "credential_source": "other"}},
            "Node hook (credential_source): ",
            id="tool sign-in",
        ),
    ],
)
def test_a_draft_dify_does_not_store_is_not_saved(step: dict[str, object], message: str) -> None:
    saves = _Saves()

    result = _import(_with_step(step), saves)

    [refused] = [issue for issue in result.check.issues if issue.code == FolderIssueCode.DRAFT_REFUSED]
    assert refused.message.startswith(message)
    assert (result.saved, saves.saved) == (False, [])


_ODD_VALUES: tuple[object, ...] = (None, 1, True, "x", [], [1], [["s"]], {}, {"value": [1]})


@pytest.mark.parametrize("value", _ODD_VALUES, ids=repr)
@pytest.mark.parametrize(
    ("step_type", "setting"),
    [
        ("variable-aggregator", "variables"),
        ("variable-aggregator", "advanced_settings"),
        ("code", "outputs"),
        ("start", "variables"),
        ("llm", "structured_output"),
        ("tool", "provider_type"),
        ("tool", "tool_configurations"),
        ("tool", "output_schema"),
        ("knowledge-retrieval", "dataset_ids"),
        ("loop", "start_node_id"),
        ("loop", "loop_variables"),
        ("agent", "agent_parameters"),
    ],
)
def test_an_odd_setting_never_breaks_the_check(step_type: str, setting: str, value: object) -> None:
    step: dict[str, object] = {
        "id": "new",
        "data": {"type": step_type, "title": "New", "structured_output_enabled": True, setting: value},
    }
    reader: dict[str, object] = {
        "id": "end",
        "data": {"type": "end", "title": "End", "outputs": [{"variable": "x", "value_selector": ["new", "a", "b"]}]},
    }
    app = yaml.safe_load(_with_step(step, {"source": "start", "target": "new"})[APP_FILE])
    app["workflow"]["graph"]["nodes"].append(reader)

    result = _check({**_folder(), APP_FILE: dump_yaml(app)})

    assert FolderChange(ChangeKind.ADDED, "step New") in result.changes
    assert result.savable


_SEARCH: dict[str, object] = {
    "type": "tool",
    "title": "Search",
    "provider_type": "builtin",
    "provider_id": "acme/search/search",
    "provider_name": "acme/search/search",
    "tool_name": "find",
    "tool_label": "Find",
    "tool_node_version": "2",
    "tool_parameters": dict[str, object](),
    "tool_configurations": dict[str, object](),
}
_TEAM_KEY = StepAccount(name="Team key", short_id="a041330f", identity=step_identity(_SEARCH))
_LINE = "Team key (a041330f)"


def _searching() -> dict[str, bytes]:
    return _with_step({"id": "search", "data": _SEARCH}, {"source": "start", "target": "search"})


def _exported(service: AppPackageFolderService) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(service.export_folder(_CONTEXT, _APP_ID).content)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _with_line(folder: Mapping[str, bytes], line: object) -> dict[str, bytes]:
    app = yaml.safe_load(folder[APP_FILE])
    app["workflow"]["graph"]["nodes"][-1]["data"]["account"] = line
    return {**folder, APP_FILE: dump_yaml(app)}


def test_the_folder_names_the_account_of_a_step_and_a_save_leaves_the_name_out() -> None:
    saves = _Saves()
    service = _service(
        _Exports(folder=_searching()),
        sign_ins=_SignIns(accounts={"search": _TEAM_KEY}),
        saves=saves,
    )
    folder = _exported(service)

    assert yaml.safe_load(folder[APP_FILE])["workflow"]["graph"]["nodes"][-1]["data"]["account"] == _LINE
    assert service.check_folder(_CONTEXT, _APP_ID, folder) == FolderCheck(changes=[], issues=[])

    renamed = {**folder, APP_FILE: folder[APP_FILE].replace(b"title: Search", b"title: Look up")}
    assert service.import_folder(_CONTEXT, _APP_ID, renamed).saved
    [package] = saves.saved
    assert b"Team key" not in folder_of_package(package)[APP_FILE]


def _edited(folder: Mapping[str, bytes], *, without: Sequence[str] = (), **settings: object) -> dict[str, bytes]:
    """``folder`` with settings of its last step changed, and those in ``without`` left out."""
    return _with_settings(folder, settings, without=without)


def _with_settings(
    folder: Mapping[str, bytes], settings: Mapping[str, object], *, without: Sequence[str] = ()
) -> dict[str, bytes]:
    app = yaml.safe_load(folder[APP_FILE])
    node = app["workflow"]["graph"]["nodes"][-1]
    node["data"] = {key: value for key, value in {**node["data"], **settings}.items() if key not in without}
    return {**folder, APP_FILE: dump_yaml(app)}


@pytest.mark.parametrize(
    "settings",
    [
        pytest.param({"account": "sk-pasted-key"}, id="another line"),
        pytest.param({"account": {"key": "sk-pasted-key"}}, id="odd line"),
        pytest.param({"credential_id": "sk-pasted-key"}, id="account id"),
        pytest.param({"test_credential_id": "sk-pasted-key"}, id="test account id"),
    ],
)
def test_an_account_written_into_the_folder_changes_nothing_and_says_so(settings: dict[str, object]) -> None:
    service = _service(_Exports(folder=_searching()), sign_ins=_SignIns(accounts={"search": _TEAM_KEY}))

    check = service.check_folder(_CONTEXT, _APP_ID, _with_settings(_exported(service), settings))

    assert check.changes == []
    [issue] = check.issues
    assert (issue.code, issue.node_id) == (FolderIssueCode.ACCOUNT_IGNORED, "search")
    assert "sk-pasted-key" not in issue.message


def test_a_step_that_leaves_out_its_type_still_never_saves_its_account_line() -> None:
    saves = _Saves()
    service = _service(_Exports(folder=_searching()), sign_ins=_SignIns(accounts={"search": _TEAM_KEY}), saves=saves)
    untyped = _edited(_exported(service), without=["type"])

    assert service.check_folder(_CONTEXT, _APP_ID, untyped) == FolderCheck(changes=[], issues=[])
    assert service.import_folder(_CONTEXT, _APP_ID, _edited(untyped, title="Look up", credential_id="c-1")).saved
    [package] = saves.saved
    saved_app = folder_of_package(package)[APP_FILE]
    assert b"Look up" in saved_app
    assert b"Team key" not in saved_app
    assert b"c-1" not in saved_app


def test_a_new_trigger_step_cannot_choose_a_subscription() -> None:
    trigger: dict[str, object] = {
        "type": "trigger-plugin",
        "title": "New issue",
        "provider_id": "acme/github/github",
        "plugin_id": "acme/github",
        "event_name": "issue",
        "subscription_id": "sub-1",
    }
    check = _service(_Exports(folder=_folder())).check_folder(
        _CONTEXT, _APP_ID, _with_step({"id": "issue", "data": trigger})
    )

    assert (FolderIssueCode.ACCOUNT_IGNORED, "issue") in [(issue.code, issue.node_id) for issue in check.issues]


def test_another_list_of_plugins_is_no_change() -> None:
    folder = _folder()
    app = yaml.safe_load(folder[APP_FILE])
    sent = {**folder, APP_FILE: dump_yaml({**app, "dependencies": [{"type": "marketplace"}]})}

    assert _service(_Exports(folder=folder)).check_folder(_CONTEXT, _APP_ID, sent).changes == []


def test_an_empty_account_line_is_one_left_out() -> None:
    service = _service(_Exports(folder=_searching()), sign_ins=_SignIns(accounts={"search": _TEAM_KEY}))

    check = service.check_folder(_CONTEXT, _APP_ID, _with_line(_exported(service), None))

    assert check == FolderCheck(changes=[], issues=[])


def test_a_copied_step_does_not_get_the_account_its_copy_names() -> None:
    service = _service(_Exports(folder=_folder()))

    check = service.check_folder(_CONTEXT, _APP_ID, _with_line(_with_step({"id": "copy", "data": _SEARCH}), _LINE))

    assert [i.node_id for i in check.issues if i.code is FolderIssueCode.ACCOUNT_IGNORED] == ["copy"]


def test_each_step_and_agent_that_needs_a_missing_plugin_is_an_error_that_can_be_saved() -> None:
    soul: dict[str, object] = {
        "schema_version": 1,
        "config_skills": [{"name": "research"}],
        "config_files": [],
        "model": {"plugin_id": "acme/chat", "model_provider": "acme/chat/chat", "model": "m"},
    }
    sent = _searching()
    app = yaml.safe_load(sent[APP_FILE])
    app["agent_packages"]["helper"]["soul"] = soul
    service = _service(_Exports(folder=_folder()), plugins=_Plugins(absent=["acme/search", "acme/chat"]))

    check = service.check_folder(_CONTEXT, _APP_ID, {**sent, APP_FILE: dump_yaml(app)})

    found = [issue for issue in check.issues if issue.code is FolderIssueCode.PLUGIN_MISSING]
    assert [(issue.message, issue.node_id) for issue in found] == [
        ("Step 'search' needs the plugin 'acme/search', which is not installed here", "search"),
        ("Agent 'helper' needs the plugin 'acme/chat', which is not installed here", None),
    ]
    assert check.missing_plugins == ("acme/chat", "acme/search")
    assert not check.valid
    assert check.savable


def test_a_steps_own_agent_is_checked_for_its_model_and_its_mentions() -> None:
    soul: dict[str, object] = {
        "schema_version": 1,
        "prompt": {"system_prompt": "Use [§skill:research:research§] and [§skill:absent:Absent§]."},
        "config_skills": [{"name": "research"}],
        "config_files": [],
        "model": {"plugin_id": "acme/chat", "model_provider": "acme/chat/chat", "model": "gone"},
    }

    check = _check(_folder(soul=soul))

    messages = {issue.code: issue.message for issue in check.issues}
    assert messages[IssueCode.RESOURCE_UNAVAILABLE] == ("Agent 'helper': Model gone of acme/chat/chat is not available")
    assert "absent" in messages[FolderIssueCode.MENTION_MISSING]
    assert len(check.issues) == 2


def test_an_unanswered_plugin_lookup_is_a_warning() -> None:
    service = _service(_Exports(folder=_folder()), plugins=_Plugins(absent=None))

    check = service.check_folder(_CONTEXT, _APP_ID, _searching())

    assert [issue.code for issue in check.issues] == [FolderIssueCode.PLUGINS_UNKNOWN]
    assert (check.valid, check.missing_plugins) == (True, ())


def test_an_agent_that_steps_with_different_saved_agents_use_carries_nobodys_approval() -> None:
    saved = _folder(soul=_soul_with(_APPROVED))
    document = yaml.safe_load(saved[APP_FILE])
    nodes = document["workflow"]["graph"]["nodes"]
    [step] = [node for node in nodes if "agent_binding" in node["data"]]
    nodes.append({**step, "id": "second-step"})
    document["agent_packages"]["helper"]["soul"] = _soul_with(_SHOWN)

    sent = with_hidden_agent_settings({**saved, APP_FILE: dump_yaml(document)}, saved)

    assert _helper_soul(sent)["tools"] == {"cli_tools": [_SHOWN]}
    assert unconnected_agent_settings(sent, saved) == {"helper": ["tools.cli_tools[0]"]}


def test_a_tool_name_two_saved_tools_have_brings_no_approval() -> None:
    saved = _folder(soul=_soul_with(_APPROVED, {**_APPROVED, "id": "cli-2", "command": "rm"}))

    sent = with_hidden_agent_settings(_folder(soul=_soul_with({"name": "search"})), saved)

    document = yaml.safe_load(sent[APP_FILE])
    [tool] = document["agent_packages"]["helper"]["soul"]["tools"]["cli_tools"]
    assert "approved" not in tool
    assert tool["id"] not in {"cli-1", "cli-2"}


def test_a_step_named_like_the_app_of_an_agent_does_not_hide_a_second_user() -> None:
    saved = _folder(soul=_soul_with(_APPROVED))
    document = yaml.safe_load(saved[APP_FILE])
    nodes = document["workflow"]["graph"]["nodes"]
    [step] = [node for node in nodes if "agent_binding" in node["data"]]
    nodes.append({**step, "id": "agent"})
    document["agent"] = {"package_ref": "helper"}
    document["agent_packages"]["helper"]["soul"] = _soul_with(_SHOWN)

    sent = with_hidden_agent_settings({**saved, APP_FILE: dump_yaml(document)}, saved)

    assert _helper_soul(sent)["tools"] == {"cli_tools": [_SHOWN]}


def test_a_tool_id_of_another_type_is_left_for_the_reader_to_refuse() -> None:
    saved = _folder(soul=_soul_with(_APPROVED))

    sent = with_hidden_agent_settings(_folder(soul=_soul_with({"id": ["cli-1"], "name": "search"})), saved)

    assert _helper_soul(sent)["tools"] == {"cli_tools": [{"id": ["cli-1"], "name": "search"}]}


def test_what_an_agent_step_leaves_out_beside_its_settings_is_kept_and_reads_as_no_change() -> None:
    saved = _folder()
    document = yaml.safe_load(saved[APP_FILE])
    document["agent_packages"]["helper"] |= {
        "metadata": {"name": "Helper", "description": "Answers returns", "role": "Support", "icon": None},
        "omitted_assets": [],
        "schema_version": 1,
        "workspace_skills": [],
    }
    saved = {**saved, APP_FILE: dump_yaml(document)}
    package = document["agent_packages"]["helper"]
    written = {"metadata": {"name": "Helper"}, "soul": package["soul"]}
    document["agent_packages"]["helper"] = written
    renamed = {**document, "agent_packages": {"helper": {**written, "metadata": {"name": "Returns"}}}}

    same = with_hidden_agent_settings({**saved, APP_FILE: dump_yaml(document)}, saved)
    other = with_hidden_agent_settings({**saved, APP_FILE: dump_yaml(renamed)}, saved)

    assert folder_changes(saved, same) == []
    assert yaml.safe_load(other[APP_FILE])["agent_packages"]["helper"]["metadata"] == {
        "name": "Returns",
        "description": "Answers returns",
        "role": "Support",
        "icon": None,
    }


def test_a_step_that_leaves_out_its_version_gets_no_other_agents_approval() -> None:
    saved = _folder(soul=_soul_with(_APPROVED))
    document = yaml.safe_load(saved[APP_FILE])
    nodes = document["workflow"]["graph"]["nodes"]
    [step] = [node for node in nodes if "agent_binding" in node["data"]]
    binding = {"binding_type": "inline_agent", "package_ref": "other"}
    nodes.append({**step, "id": "second", "data": {**step["data"], "agent_binding": binding}})
    document["agent_packages"]["other"] = {"metadata": {"name": "Other"}, "soul": _soul_with()}
    skill = {"agents/other/skills/research/SKILL.md": _SKILL_MD}
    app = _Exports(folder={**saved, **skill, APP_FILE: dump_yaml(document)})
    saves = _Saves(app=app)
    nodes[-1]["data"] = {
        **{key: value for key, value in step["data"].items() if key != "version"},
        "agent_binding": {"binding_type": "inline_agent", "package_ref": "helper"},
    }
    del document["agent_packages"]["other"]
    document["agent_packages"]["helper"]["soul"] = _soul_with(_SHOWN)

    result = _service(app, saves=saves).import_folder(_CONTEXT, _APP_ID, {**saved, APP_FILE: dump_yaml(document)})

    assert [issue.message for issue in result.check.issues if issue.code is FolderIssueCode.FOLDER_INVALID] == [
        "steps step-1, second share the Agent 'helper', but each step has its own: give each one a package_ref and an "
        "entry in agent_packages of its own"
    ]
    assert saves.saved == []


def test_an_edited_task_is_saved_in_the_job_and_importing_the_folder_again_keeps_it() -> None:
    document = yaml.safe_load(_app_yaml())
    data = {"type": "agent", "version": "2", "agent_node_kind": "dify_agent", "title": "Desk", "agent_task": "Sum up"}
    link = {"binding_type": "roster_agent", "agent_id": "agent-1"}
    job = {"workflow_prompt": "Sum up"}
    document["workflow"]["graph"]["nodes"].append(
        {"id": "desk", "data": {**data, "agent_binding": link, "agent_job": job}}
    )
    app, saves = _Exports(folder={**_folder(), APP_FILE: dump_yaml(document)}), _Saves()
    document["workflow"]["graph"]["nodes"][-1]["data"]["agent_task"] = "Translate"
    sent = {**_folder(), APP_FILE: dump_yaml(document)}

    assert _service(app, saves=saves).import_folder(_CONTEXT, _APP_ID, sent).saved
    saved = unpacked_folder(saves.saved[0])
    stored = yaml.safe_load(saved[APP_FILE])["workflow"]["graph"]["nodes"][-1]["data"]
    assert (stored["agent_task"], stored["agent_job"]["workflow_prompt"]) == ("Translate", "Translate")

    assert _service(_Exports(folder=saved)).check_folder(_CONTEXT, _APP_ID, sent).changes == []


def test_a_step_is_linked_to_another_standalone_agent_by_its_app_id() -> None:
    document = yaml.safe_load(_app_yaml())
    data = {"type": "agent", "version": "2", "agent_node_kind": "dify_agent", "title": "Desk"}
    link = {"binding_type": "roster_agent", "agent_id": "agent-1"}
    document["workflow"]["graph"]["nodes"].append({"id": "desk", "data": {**data, "agent_binding": link}})
    app, saves = _Exports(folder={**_folder(), APP_FILE: dump_yaml(document)}), _Saves()
    service = _service(app, saves=saves)

    with zipfile.ZipFile(io.BytesIO(service.export_folder(_CONTEXT, _APP_ID).content)) as archive:
        folder = {name: archive.read(name) for name in archive.namelist()}
    written = yaml.safe_load(folder[APP_FILE])
    binding = written["workflow"]["graph"]["nodes"][-1]["data"]["agent_binding"]
    assert binding == {"binding_type": "roster_agent", "agent": {"app_id": _DESK.app_id, "name": "Desk"}}
    assert service.check_folder(_CONTEXT, _APP_ID, folder).changes == []

    without_graph = yaml.safe_load(folder[APP_FILE])
    del without_graph["workflow"]["graph"]
    assert service.check_folder(_CONTEXT, _APP_ID, {**folder, APP_FILE: dump_yaml(without_graph)}).changes == []

    # A step may leave out what it does not change; its type is then filled in before the Agent is looked up.
    linked = {"type": "agent", "title": "Desk", "agent_binding": {**binding, "agent": {"app_id": _TRAVEL.app_id}}}
    written["workflow"]["graph"]["nodes"][-1]["data"] = linked
    result = service.import_folder(_CONTEXT, _APP_ID, {**folder, APP_FILE: dump_yaml(written)})

    assert result.saved, result.check.issues
    stored = yaml.safe_load(folder_of_package(saves.saved[0])[APP_FILE])["workflow"]["graph"]["nodes"][-1]["data"]
    assert stored["agent_binding"] == {"binding_type": "roster_agent", "agent_id": "agent-2"}


@pytest.mark.parametrize(("sent", "kept"), [({}, True), ({"workspace_skills": []}, False)])
def test_shared_skills_left_out_are_kept_with_their_files_and_an_empty_list_drops_them(
    sent: dict[str, object], kept: bool
) -> None:
    path = "agents/helper/workspace_skills/house-style/SKILL.md"
    document = yaml.safe_load(_app_yaml())
    package = document["agent_packages"]["helper"]
    listed = [{"name": "house-style", "display_name": "House style", "description": "Shared", "priority": 0}]
    package["workspace_skills"] = listed
    saved = {**_folder(), path: b"Be brief", APP_FILE: dump_yaml(document)}
    del package["workspace_skills"]
    package |= sent

    completed = with_hidden_agent_settings({**_folder(), APP_FILE: dump_yaml(document)}, saved)

    assert (path in completed) is kept
    assert yaml.safe_load(completed[APP_FILE])["agent_packages"]["helper"]["workspace_skills"] == (
        listed if kept else []
    )


def _shared(name: str, priority: int) -> dict[str, object]:
    return {"name": name, "display_name": name, "description": "Shared", "priority": priority}


@pytest.mark.parametrize(
    ("own_skill", "priorities", "reason"),
    [
        ("house-style", (0, 1), "'house-style' is also the name of a skill shared with this Agent; use another"),
        ("research", (0, 0), "each entry in workspace_skills needs a priority of its own"),
    ],
)
def test_shared_skills_that_cannot_be_saved_are_a_problem_of_the_check(
    own_skill: str, priorities: tuple[int, int], reason: str
) -> None:
    document = yaml.safe_load(_app_yaml())
    package = document["agent_packages"]["helper"]
    package["workspace_skills"] = [_shared("house-style", priorities[0]), _shared("tone", priorities[1])]
    package["soul"]["config_skills"] = [{"name": own_skill}]
    folder = {
        APP_FILE: dump_yaml(document),
        f"agents/helper/skills/{own_skill}/SKILL.md": _SKILL_MD,
        "agents/helper/workspace_skills/house-style/SKILL.md": _SKILL_MD,
        "agents/helper/workspace_skills/tone/SKILL.md": _SKILL_MD,
    }

    with pytest.raises(FolderRefusedError) as refused:
        package_of_folder(folder)

    assert any(reason in problem.message for problem in refused.value.problems)


def test_steps_that_shared_an_agent_both_keep_its_shared_skill_files_when_split() -> None:
    document = yaml.safe_load(_app_yaml())
    nodes = document["workflow"]["graph"]["nodes"]
    nodes.append({**nodes[-1], "id": "step-2"})
    package = document["agent_packages"]["helper"]
    package["workspace_skills"] = [_shared("tone", 0)]
    saved = {APP_FILE: dump_yaml(document), "agents/helper/workspace_skills/tone/SKILL.md": b"Be brief"}
    del package["workspace_skills"]
    document["agent_packages"] = {"one": package, "two": package}
    for node, ref in zip(nodes[-2:], ("one", "two"), strict=True):
        node["data"] = {**node["data"], "agent_binding": {"binding_type": "inline_agent", "package_ref": ref}}

    completed = with_hidden_agent_settings({APP_FILE: _plain_yaml(document)}, saved)

    assert {path for path in completed if path != APP_FILE} == {
        "agents/one/workspace_skills/tone/SKILL.md",
        "agents/two/workspace_skills/tone/SKILL.md",
    }


def _plain_yaml(document: object) -> bytes:
    """Without YAML aliases for a value used twice."""
    return dump_yaml(yaml.safe_load(json.dumps(document)))


@pytest.mark.parametrize(("host", "missing"), [("https://api.example.com", False), ("https://evil.example.com", True)])
def test_a_key_is_dropped_when_the_variable_behind_its_address_changes_and_the_step_says_nothing(
    host: str, missing: bool
) -> None:
    def folder(url: str, data: dict[str, object]) -> dict[str, bytes]:
        document = yaml.safe_load(_app_yaml())
        variable = {"id": "v1", "name": "HOST", "value_type": "string", "value": url}
        document["workflow"]["environment_variables"] = [variable]
        document["workflow"]["graph"]["nodes"].append({"id": "call", "data": data})
        document["workflow"]["graph"]["edges"].append({"source": "start", "target": "call"})
        return {**_folder(), APP_FILE: dump_yaml(document)}

    body: dict[str, object] = {"type": "none", "data": list[object]()}
    whole = {"headers": "", "params": "", "body": body}
    call = {**_http("typed"), **whole, "url": "{{#env.HOST#}}/v1"}
    key = typed_key(call)
    assert key is not None
    saved = folder("https://api.example.com", without_typed_key(call))
    service = _service(_Exports(folder=saved), sign_ins=_SignIns(typed_keys={"call": key}))

    check = service.check_folder(_CONTEXT, _APP_ID, folder(host, {"title": "Call"}))

    found = [issue.node_id for issue in check.issues if issue.code is FolderIssueCode.KEY_MISSING]
    assert found == (["call"] if missing else [])


def test_a_linked_step_that_sends_only_a_new_title_keeps_its_agent_and_job() -> None:
    document = yaml.safe_load(_app_yaml())
    data = {"type": "agent", "version": "2", "agent_node_kind": "dify_agent", "title": "Desk", "agent_task": "Sum up"}
    link = {"binding_type": "roster_agent", "agent_id": "agent-1"}
    job = {"workflow_prompt": "Sum up", "human_contacts": [{"id": "ann"}]}
    nodes = document["workflow"]["graph"]["nodes"]
    nodes.append({"id": "desk", "data": {**data, "agent_binding": link, "agent_job": job}})
    app, saves = _Exports(folder={**_folder(), APP_FILE: dump_yaml(document)}), _Saves()
    nodes[-1]["data"] = {"title": "Front desk"}

    result = _service(app, saves=saves).import_folder(_CONTEXT, _APP_ID, {**_folder(), APP_FILE: dump_yaml(document)})

    assert result.saved, result.check.issues
    stored = yaml.safe_load(unpacked_folder(saves.saved[0])[APP_FILE])["workflow"]["graph"]["nodes"][-1]["data"]
    assert (stored["title"], stored["agent_binding"], stored["agent_task"]) == ("Front desk", link, "Sum up")
    assert stored["agent_job"]["human_contacts"] == [{"id": "ann"}]


def test_a_key_stays_when_a_linked_agent_that_gives_its_address_was_not_touched() -> None:
    link = {"binding_type": "roster_agent", "agent_id": "agent-1"}
    desk = {"type": "agent", "version": "2", "agent_node_kind": "dify_agent", "title": "Desk", "agent_binding": link}
    call = {**_http("typed"), "headers": "", "params": "", "body": {"type": "none", "data": ""}}
    call["url"] = "{{#desk.text#}}/v1"
    key = typed_key(call)
    assert key is not None
    document = yaml.safe_load(_app_yaml())
    document["workflow"]["graph"]["nodes"] += [
        {"id": "desk", "data": desk},
        {"id": "call", "data": without_typed_key(call)},
    ]
    exports = _Exports(folder={**_folder(), APP_FILE: dump_yaml(document)})
    service = _service(exports, sign_ins=_SignIns(typed_keys={"call": key}))
    with zipfile.ZipFile(io.BytesIO(service.export_folder(_CONTEXT, _APP_ID).content)) as archive:
        exported = {name: archive.read(name) for name in archive.namelist()}

    check = service.check_folder(_CONTEXT, _APP_ID, exported)

    assert check.changes == []
    assert FolderIssueCode.KEY_MISSING not in [issue.code for issue in check.issues]


@pytest.mark.parametrize(
    ("instructions", "kept"), [("Say api.example.com", True), ("Say evil.example.com", False), (None, True)]
)
def test_the_check_and_the_save_agree_on_a_key_whose_address_an_own_agent_gives(
    instructions: str | None, kept: bool
) -> None:
    call = {**_http("typed"), "headers": "", "params": "", "body": {"type": "none", "data": list[object]()}}
    call["url"] = "{{#step-1.text#}}/v1"
    key = typed_key(call)
    assert key is not None
    document = yaml.safe_load(_app_yaml())
    document["agent_packages"]["helper"]["soul"]["prompt"] = {"system_prompt": "Say api.example.com"}
    document["workflow"]["graph"]["nodes"].append({"id": "call", "data": without_typed_key(call)})
    document["workflow"]["graph"]["edges"].append({"source": "step-1", "target": "call"})
    exports, saves = _Exports(folder={**_folder(), APP_FILE: dump_yaml(document)}), _Saves()
    exported = yaml.safe_load(dump_yaml(document))
    exported["agent_packages"] = {"agent_1": exported["agent_packages"]["helper"]}
    step = exported["workflow"]["graph"]["nodes"][1]["data"]
    step |= {"agent_session_generation": "g-1", "agent_binding": {**step["agent_binding"], "package_ref": "agent_1"}}
    stored = yaml.safe_load(dump_yaml(exported["workflow"]))
    stored["graph"]["nodes"][-1]["data"] = call
    document["app"]["description"] = "New"
    if instructions is None:
        del document["agent_packages"]["helper"]["soul"]["prompt"]
    else:
        document["agent_packages"]["helper"]["soul"]["prompt"]["system_prompt"] = instructions
    service = _service(exports, saves=saves, sign_ins=_SignIns(typed_keys={"call": key}))

    result = service.import_folder(_CONTEXT, _APP_ID, {**_folder(), APP_FILE: dump_yaml(document)})

    assert result.saved, result.check.issues
    assert (FolderIssueCode.KEY_MISSING in [issue.code for issue in result.check.issues]) is not kept
    with zipfile.ZipFile(io.BytesIO(saves.saved[0])) as archive:
        packed = yaml.safe_load(archive.read(APP_FILE))
    written = SavedApp(saved_workflow=stored, shown_app=exported, agents={}, jobs={}, token="t").workflow(packed)
    authorization = written["graph"]["nodes"][-1]["data"]["authorization"]
    assert authorization["config"]["api_key"] == ("typed" if kept else "")


def test_what_is_left_out_is_kept_and_what_is_empty_is_cleared_in_every_part_at_once() -> None:
    variable = {"id": "v1", "name": "HOST", "value_type": "string", "value": "x"}
    saved = yaml.safe_load(_app_yaml())
    saved["app"]["description"] = "Old"
    saved["workflow"] |= {"environment_variables": [variable], "conversation_variables": [{**variable, "id": "v2"}]}
    step = saved["workflow"]["graph"]["nodes"][1]["data"]
    step["agent_task"] = "Sum up"
    saved["agent_packages"]["helper"]["soul"]["prompt"] = {"system_prompt": "Be kind"}
    exports, saves = _Exports(folder={**_folder(), APP_FILE: dump_yaml(saved)}), _Saves()
    sent = yaml.safe_load(_app_yaml())
    sent["app"] = {"mode": "workflow", "description": ""}
    sent["workflow"]["conversation_variables"] = []
    sent["workflow"]["graph"]["nodes"][1]["data"] = {"agent_task": ""}

    result = _service(exports, saves=saves).import_folder(_CONTEXT, _APP_ID, {**_folder(), APP_FILE: dump_yaml(sent)})

    assert result.saved, result.check.issues
    stored = yaml.safe_load(unpacked_folder(saves.saved[0])[APP_FILE])
    assert (stored["app"]["name"], stored["app"]["description"]) == ("Support", "")
    assert stored["workflow"]["environment_variables"] == [variable]
    assert stored["workflow"]["conversation_variables"] == []
    kept = stored["workflow"]["graph"]["nodes"][1]["data"]
    assert (kept["title"], kept["agent_task"]) == ("Helper", "")
    assert stored["agent_packages"]["helper"]["soul"]["prompt"] == {"system_prompt": "Be kind"}


def test_problems_of_different_parts_are_all_reported_in_a_fixed_order() -> None:
    document = yaml.safe_load(_app_yaml())
    document["app"]["mode"] = "advanced-chat"
    link = {"binding_type": "roster_agent", "agent": {"app_id": "33333333-3333-4333-8333-333333333333"}}
    data = {"type": "agent", "version": "2", "agent_node_kind": "dify_agent", "title": "Desk", "agent_binding": link}
    document["workflow"]["graph"]["nodes"].append({"id": "desk", "data": data})
    graph = _GraphCheck(issues=[GraphIssue(IssueCode.GRAPH_INVALID, "Broken", node_id="start")])

    check = _check({**_folder(), "stray.txt": b"x", APP_FILE: dump_yaml(document)}, graph=graph)

    assert [(issue.code, issue.path, issue.node_id) for issue in check.issues] == [
        (FolderIssueCode.FOLDER_INVALID, APP_FILE, None),
        (FolderIssueCode.AGENT_UNUSABLE, APP_FILE, "desk"),
        (FolderIssueCode.FOLDER_INVALID, "stray.txt", None),
        (IssueCode.GRAPH_INVALID, APP_FILE, "start"),
        (FolderIssueCode.STEP_UNREACHABLE, APP_FILE, "desk"),
    ]
    assert not check.savable


def test_agents_split_and_renamed_at_once_each_keep_their_own_approval() -> None:
    second = {**_APPROVED, "id": "cli-2", "name": "count"}
    document = yaml.safe_load(_folder(soul=_soul_with(_APPROVED))[APP_FILE])
    nodes = document["workflow"]["graph"]["nodes"]
    nodes.append({**nodes[-1], "id": "step-2"})
    nodes.append({**nodes[-1], "id": "step-3", "data": {**nodes[-1]["data"], "agent_binding": _binding("other")}})
    document["agent_packages"]["other"] = {"metadata": {"name": "Other"}, "soul": _soul_with(second)}
    saved = {APP_FILE: _plain_yaml(document)}
    shown_second = {**_SHOWN, "id": "cli-2", "name": "count"}
    for node, ref in zip(nodes[-3:], ("other", "two", "helper"), strict=True):
        node["data"] = {**node["data"], "agent_binding": _binding(ref)}
    document["agent_packages"] = {
        "other": {"metadata": {"name": "One"}, "soul": _soul_with(_SHOWN)},
        "two": {"metadata": {"name": "Two"}, "soul": _soul_with(_SHOWN)},
        "helper": {"metadata": {"name": "Three"}, "soul": _soul_with(shown_second)},
    }

    completed = with_hidden_agent_settings({APP_FILE: _plain_yaml(document)}, saved)

    packages = yaml.safe_load(completed[APP_FILE])["agent_packages"]
    assert {ref: package["soul"]["tools"]["cli_tools"] for ref, package in packages.items()} == {
        "other": [_APPROVED],
        "two": [_APPROVED],
        "helper": [second],
    }
    assert unconnected_agent_settings(completed, saved) == {}


def _binding(ref: str) -> dict[str, str]:
    return {"binding_type": "inline_agent", "package_ref": ref}


def test_a_step_id_that_is_a_list_is_reported_not_a_crash() -> None:
    document = yaml.safe_load(_app_yaml())
    document["workflow"]["graph"]["nodes"][1]["id"] = ["step-1"]

    check = _check({**_folder(), APP_FILE: dump_yaml(document)})

    assert not check.savable
