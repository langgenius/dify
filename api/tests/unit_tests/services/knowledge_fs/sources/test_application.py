"""Sources use cases: which operation and resource each asks access for, and when an edit starts a new import."""

from collections.abc import Callable
from dataclasses import dataclass, field

import pytest
from pydantic import JsonValue

from enums.knowledge_fs import KnowledgeFSSourceStatus, KnowledgeFSSourceType, KnowledgeFSSyncPolicyMode
from machinery.context import RequestContext
from services.knowledge_fs.documents.contracts import KnowledgeFSDeletionMode
from services.knowledge_fs.errors import KnowledgeFSAccessDeniedError
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.sources.adapters import RemoteSourcesGateway, RemoteSyncPolicyRevisions
from services.knowledge_fs.sources.application import SourcesService
from services.knowledge_fs.sources.contracts import (
    ContentReselection,
    ImportedSourceUpdate,
    KnowledgeFSSourceAuthKind,
    NewSource,
    NewSourceConnection,
    OnlineDocumentItem,
    OnlineDocumentSelection,
    SourceEdit,
    SourceWorkflow,
    SyncPolicyChange,
    SyncPolicySetting,
    WebsiteSelection,
)
from services.knowledge_fs.sources.errors import SourceSelectionKindChangedError
from services.knowledge_fs.sources.replies import read_source_workflow
from tests.helpers.unit.knowledge_fs_console import REMOTE_ERRORS, RecordingRemote
from tests.helpers.unit.knowledge_fs_space_access import RecordingSpaceAccess
from tests.unit_tests.controllers.console.knowledge_fs.sources_cases import (
    CONNECTION,
    CONNECTION_PAGE,
    DELETION_ACCEPTED,
    POLICY,
    PROVIDERS_REPLY,
    SOURCE_ONLINE_DOCUMENT,
    SOURCE_PAGE,
    SOURCE_REPLY,
    WORKFLOW,
)

CONTEXT = RequestContext(request_id="request-1", trace_id=None, account_id="account-1", active_workspace_id="ws-1")
SPACE = "control-1"
INTERVAL = SyncPolicySetting(mode=KnowledgeFSSyncPolicyMode.INTERVAL, enabled=True, custom_interval_seconds=None)
SAME_URLS = ("https://example.com/blog?page=2", "https://example.com/docs")


@dataclass
class _Reimports:
    """Starts every import with the recorded run; records what was started."""

    started: list[dict[str, object]] = field(default_factory=list)

    def start(
        self,
        *,
        workspace_id: str,
        account_id: str,
        control_space_id: str,
        source_id: str,
        content: ContentReselection,
        source_update: ImportedSourceUpdate,
        idempotency_key: str,
    ) -> SourceWorkflow:
        self.started.append(
            {
                "workspace_id": workspace_id,
                "account_id": account_id,
                "control_space_id": control_space_id,
                "source_id": source_id,
                "content": content,
                "source_update": source_update,
                "idempotency_key": idempotency_key,
            }
        )
        return read_source_workflow(WORKFLOW)


@dataclass
class _World:
    service: SourcesService
    access: RecordingSpaceAccess
    remote: RecordingRemote
    reimports: _Reimports


def _world(*replies: JsonValue, remote: RecordingRemote | None = None) -> _World:
    access = RecordingSpaceAccess()
    remote = remote or RecordingRemote(replies=list(replies))
    reimports = _Reimports()
    calls = KnowledgeFSRemoteCalls(load_remote=lambda: remote)
    service = SourcesService(
        space_access=access,
        gateway=RemoteSourcesGateway(remote=calls),
        policy_revisions=RemoteSyncPolicyRevisions(remote=calls),
        reimports=reimports,
    )
    return _World(service, access, remote, reimports)


def _edit(
    *,
    content: ContentReselection | None = None,
    sync_policy: SyncPolicySetting | None = None,
    expected_version: int | None = None,
    name: str | None = None,
) -> SourceEdit:
    return SourceEdit(
        expected_version=expected_version,
        name=name,
        uri=None,
        status=None,
        metadata=None,
        provider_parameters=None,
        sync_after_update=None,
        sync_policy=sync_policy,
        content=content,
    )


def _asked(world: _World) -> list[tuple[object, object]]:
    return [(asked["operation"], asked["resource_id"]) for asked in world.access.asked]


Use = Callable[[SourcesService], object]
_OP = KnowledgeFSOperation

# Each use case: the call, the reply KnowledgeFS sends, the operation asked for and the resource it names.
_USE_CASES: dict[str, tuple[Use, JsonValue, KnowledgeFSOperation, str | None]] = {
    "list_source_providers": (
        lambda service: service.list_source_providers(context=CONTEXT, control_space_id=SPACE),
        PROVIDERS_REPLY,
        _OP.LIST_SOURCE_PROVIDERS,
        None,
    ),
    "list_source_connections": (
        lambda service: service.list_source_connections(context=CONTEXT, control_space_id=SPACE, cursor=None, limit=5),
        CONNECTION_PAGE,
        _OP.LIST_SOURCE_CONNECTIONS,
        None,
    ),
    "create_source_connection": (
        lambda service: service.create_source_connection(
            context=CONTEXT,
            control_space_id=SPACE,
            connection=NewSourceConnection(
                provider_id="notion",
                name="Notion",
                auth_kind=KnowledgeFSSourceAuthKind.API_KEY,
                configuration={},
                credentials={"key": "secret"},
            ),
        ),
        CONNECTION,
        _OP.CREATE_SOURCE_CONNECTION,
        None,
    ),
    "refresh_source_connection": (
        lambda service: service.refresh_source_connection(
            context=CONTEXT, control_space_id=SPACE, connection_id="conn-1", expected_version=1
        ),
        CONNECTION,
        _OP.REFRESH_SOURCE_CONNECTION,
        None,
    ),
    "list_sources": (
        lambda service: service.list_sources(context=CONTEXT, control_space_id=SPACE, cursor="c", limit=5),
        SOURCE_PAGE,
        _OP.LIST_SOURCES,
        None,
    ),
    "get_source": (
        lambda service: service.get_source(context=CONTEXT, control_space_id=SPACE, source_id="src-1"),
        SOURCE_REPLY,
        _OP.GET_SOURCE,
        "src-1",
    ),
    "delete_source": (
        lambda service: service.delete_source(
            context=CONTEXT,
            control_space_id=SPACE,
            source_id="src-1",
            expected_revision=3,
            documents=KnowledgeFSDeletionMode.KEEP,
            idempotency_key="k",
        ),
        DELETION_ACCEPTED,
        _OP.DELETE_SOURCE,
        "src-1",
    ),
    "sync_source": (
        lambda service: service.sync_source(
            context=CONTEXT, control_space_id=SPACE, source_id="src-1", idempotency_key="k"
        ),
        WORKFLOW,
        _OP.SYNC_SOURCE,
        "src-1",
    ),
    "get_sync_policy": (
        lambda service: service.get_sync_policy(context=CONTEXT, control_space_id=SPACE, source_id="src-1"),
        POLICY,
        _OP.GET_SOURCE_SYNC_POLICY,
        "src-1",
    ),
    "update_sync_policy": (
        lambda service: service.update_sync_policy(
            context=CONTEXT,
            control_space_id=SPACE,
            source_id="src-1",
            change=SyncPolicyChange(setting=INTERVAL, expected_revision=2, expected_source_version=3),
        ),
        POLICY,
        _OP.UPDATE_SOURCE_SYNC_POLICY,
        "src-1",
    ),
    "edit_source_name_only": (
        lambda service: service.edit_source(
            context=CONTEXT, control_space_id=SPACE, source_id="src-1", edit=_edit(name="Renamed")
        ),
        SOURCE_REPLY,
        _OP.UPDATE_SOURCE,
        "src-1",
    ),
}


@pytest.mark.parametrize("name", sorted(_USE_CASES))
def test_each_use_case_asks_access_for_its_own_operation_and_resource(name: str) -> None:
    use, reply, operation, resource_id = _USE_CASES[name]
    world = _world(reply)

    use(world.service)

    assert world.access.asked == [
        {
            "workspace_id": "ws-1",
            "account_id": "account-1",
            "control_space_id": SPACE,
            "operation": operation,
            "resource_id": resource_id,
        }
    ]
    assert len(world.remote.requests) == 1


@pytest.mark.parametrize("name", sorted(_USE_CASES))
def test_a_refused_grant_forwards_nothing(name: str) -> None:
    use, reply, _, _ = _USE_CASES[name]
    world = _world(reply)
    world.access.refusal = KnowledgeFSAccessDeniedError("denied")

    with pytest.raises(KnowledgeFSAccessDeniedError):
        use(world.service)

    assert world.remote.requests == []


def test_create_source_forwards_the_new_source() -> None:
    world = _world(SOURCE_REPLY)

    source = world.service.create_source(
        context=CONTEXT,
        control_space_id=SPACE,
        source=NewSource(
            connection_id=None,
            credentials=None,
            metadata={},
            name="Docs",
            permission_scope=(),
            status=None,
            type=KnowledgeFSSourceType.WEB,
            uri="https://example.com/docs",
        ),
    )

    assert source.id == "src-1"
    assert _asked(world) == [(_OP.CREATE_SOURCE, None)]


def test_a_policy_only_edit_sends_the_policy_at_its_current_revision() -> None:
    world = _world(SOURCE_REPLY, POLICY, SOURCE_REPLY)

    world.service.edit_source(
        context=CONTEXT, control_space_id=SPACE, source_id="src-1", edit=_edit(sync_policy=INTERVAL)
    )

    assert _asked(world) == [
        (_OP.GET_SOURCE, "src-1"),
        (_OP.GET_SOURCE_SYNC_POLICY, "src-1"),
        (_OP.UPDATE_SOURCE, "src-1"),
    ]
    update = world.remote.requests[2]["payload"]
    assert update == {
        "expectedVersion": 3,
        "syncPolicy": {"enabled": True, "mode": "interval"},
        "expectedPolicyRevision": 2,
    }


def test_a_policy_edit_of_a_source_without_a_policy_expects_revision_zero() -> None:
    remote = RecordingRemote(
        replies=[SOURCE_REPLY, None, SOURCE_REPLY], error=REMOTE_ERRORS["resource_not_found"](), error_at=1
    )
    world = _world(remote=remote)

    world.service.edit_source(
        context=CONTEXT, control_space_id=SPACE, source_id="src-1", edit=_edit(sync_policy=INTERVAL)
    )

    assert world.remote.requests[2]["payload"] == {
        "expectedVersion": 3,
        "syncPolicy": {"enabled": True, "mode": "interval"},
        "expectedPolicyRevision": 0,
    }


def test_reselecting_the_same_pages_updates_without_an_import() -> None:
    world = _world(SOURCE_REPLY, POLICY, SOURCE_REPLY)
    content = ContentReselection(selection=WebsiteSelection(source_urls=SAME_URLS), sync_policy=INTERVAL)

    source = world.service.edit_source(
        context=CONTEXT, control_space_id=SPACE, source_id="src-1", edit=_edit(content=content, expected_version=7)
    )

    assert world.reimports.started == []
    assert source.sync_workflow is None
    assert world.remote.requests[2]["payload"] == {
        "expectedVersion": 7,
        "syncPolicy": {"enabled": True, "mode": "interval"},
        "expectedPolicyRevision": 2,
    }


def test_new_pages_disable_the_source_import_them_and_return_it_with_the_run() -> None:
    world = _world(SOURCE_REPLY, SOURCE_REPLY)
    content = ContentReselection(
        selection=WebsiteSelection(source_urls=("https://example.com/new",)), sync_policy=INTERVAL
    )

    source = world.service.edit_source(
        context=CONTEXT, control_space_id=SPACE, source_id="src-1", edit=_edit(content=content, name="Docs 2")
    )

    assert _asked(world) == [(_OP.GET_SOURCE, "src-1"), (_OP.GET_SOURCE, "src-1")]
    assert world.reimports.started == [
        {
            "workspace_id": "ws-1",
            "account_id": "account-1",
            "control_space_id": SPACE,
            "source_id": "src-1",
            "content": content,
            "source_update": ImportedSourceUpdate(
                expected_version=3,
                metadata=None,
                name="Docs 2",
                provider_parameters=None,
                status=KnowledgeFSSourceStatus.DISABLED,
                uri=None,
            ),
            "idempotency_key": "source-edit:src-1:3",
        }
    ]
    assert source.sync_workflow == read_source_workflow(WORKFLOW)


def test_new_connector_items_clear_the_recorded_provider_selection() -> None:
    world = _world(SOURCE_ONLINE_DOCUMENT, SOURCE_ONLINE_DOCUMENT)
    item = OnlineDocumentItem(
        provider_item_id="item-2",
        page_id="page-2",
        workspace_id="notion-ws",
        type="page",
        name=None,
        etag=None,
        last_edited_time=None,
    )
    content = ContentReselection(selection=OnlineDocumentSelection(items=(item,)), sync_policy=INTERVAL)

    world.service.edit_source(context=CONTEXT, control_space_id=SPACE, source_id="src-1", edit=_edit(content=content))

    update = world.reimports.started[0]["source_update"]
    assert isinstance(update, ImportedSourceUpdate)
    assert update.metadata == {"__knowledgeFsProviderSelection": None}


def test_another_kind_of_content_is_refused_after_reading_the_source_only() -> None:
    world = _world(SOURCE_REPLY)
    item = OnlineDocumentItem(
        provider_item_id="item-1",
        page_id="page-1",
        workspace_id="notion-ws",
        type="page",
        name=None,
        etag=None,
        last_edited_time=None,
    )
    content = ContentReselection(selection=OnlineDocumentSelection(items=(item,)), sync_policy=INTERVAL)

    with pytest.raises(SourceSelectionKindChangedError):
        world.service.edit_source(
            context=CONTEXT, control_space_id=SPACE, source_id="src-1", edit=_edit(content=content)
        )

    assert _asked(world) == [(_OP.GET_SOURCE, "src-1")]
    assert world.reimports.started == []
