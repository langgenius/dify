import logging
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from unittest.mock import MagicMock, Mock, patch
from uuid import uuid4

import pytest
import socketio
from engineio.socket import Socket
from gevent.pool import Group
from socketio.exceptions import TimeoutError as SocketIOTimeoutError
from socketio.packet import Packet
from sqlalchemy.orm import Session, sessionmaker

from core.rbac import RBACPermission, RBACResourceScope
from enums import CloudPlan, DeploymentEdition
from enums.account import TenantAccountJoinStatus, TenantAccountRole
from extensions.ext_redis import RedisClientWrapper
from graphon.file import helpers as file_helpers
from models.account import Account, Tenant, TenantAccountJoin
from models.model import App, AppMode
from repositories.account.repository import SQLAlchemyAccountRepository
from repositories.workflow_collaboration_repository import WorkflowCollaborationRepository, WorkflowSessionInfo
from services.account_avatar_service import AccountAvatarService
from services.workflow_collaboration_service import (
    SYNC_REQUEST_TIMEOUT_SECONDS,
    WorkflowCollaborationMemberDisabledError,
    WorkflowCollaborationNotEntitledError,
    WorkflowCollaborationService,
    WorkflowPageResume,
)
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.model_factories import make_account, make_app, make_upload_file
from tests.helpers.unit.services.workflow_collaboration_fixtures import RedisState, seed_session, seed_sessions

ServiceFixture = tuple[WorkflowCollaborationService, WorkflowCollaborationRepository, Mock]


@pytest.fixture
def collaboration_redis(
    redis_transport: tuple[RedisClientWrapper, MagicMock], monkeypatch: pytest.MonkeyPatch
) -> RedisClientWrapper:
    client, commands = redis_transport
    commands.side_effect = RedisState().execute
    monkeypatch.setattr("repositories.workflow_collaboration_repository.redis_client", client)
    return client


@pytest.fixture
def real_service(collaboration_redis: RedisClientWrapper) -> ServiceFixture:
    assert collaboration_redis._require_client() is not None
    repository = WorkflowCollaborationRepository()
    socketio = Mock()
    return WorkflowCollaborationService(repository, socketio, server_id="server-1"), repository, socketio


@pytest.fixture
def socket_servers(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[], socketio.Server]]:
    """Use actual Socket.IO sessions and own the lifetime of their heartbeat tasks."""
    tasks = Group()

    def create_server() -> socketio.Server:
        server = socketio.Server(async_mode="gevent")
        monkeypatch.setattr(server, "start_background_task", tasks.spawn)
        return server

    try:
        yield create_server
    finally:
        tasks.kill()


def _connect_editor(server: socketio.Server, user_id: str = "u-1") -> tuple[str, Socket]:
    """Attach a transport and admit its authenticated identity without opening a port."""
    eio_sid = uuid4().hex
    transport = Socket(server.eio, eio_sid)
    server.eio.sockets[eio_sid] = transport
    sid = server.manager.connect(eio_sid, "/")
    assert isinstance(sid, str)
    server.save_session(sid, {"user_id": user_id, "tenant_id": "t-1"})
    return sid, transport


@pytest.fixture(autouse=True)
def _seed_memberships(sqlite_session: Session) -> None:
    """Provide active seats for workflow collaborators unless a test explicitly disables a seat."""
    sqlite_session.add_all(
        [
            _membership(tenant_id="t-1", account_id="u-1"),
            _membership(tenant_id="t-1", account_id="u-2"),
            _membership(tenant_id="tenant-1", account_id="user-1"),
            _membership(tenant_id="tenant-other", account_id="user-1"),
            _membership(tenant_id="tenant-1", account_id="owner-1", role=TenantAccountRole.OWNER),
        ]
    )
    sqlite_session.commit()


def _membership(
    *,
    tenant_id: str,
    account_id: str,
    role: TenantAccountRole = TenantAccountRole.EDITOR,
    status: TenantAccountJoinStatus = TenantAccountJoinStatus.ACTIVE,
) -> TenantAccountJoin:
    return TenantAccountJoin(tenant_id=tenant_id, account_id=account_id, role=role, status=status)


def _app(*, app_id: str, tenant_id: str, maintainer: str | None = None) -> App:
    return make_app(
        app_id=app_id,
        tenant_id=tenant_id,
        name="Workflow app",
        mode=AppMode.WORKFLOW,
        icon_background="#ffffff",
        enable_site=False,
        enable_api=False,
        maintainer=maintainer,
    )


class TestWorkflowCollaborationService:
    @pytest.mark.parametrize(
        ("edition", "plan", "enabled", "allowed"),
        [
            (DeploymentEdition.CLOUD, CloudPlan.SANDBOX, True, False),
            (DeploymentEdition.CLOUD, CloudPlan.PROFESSIONAL, True, True),
            (DeploymentEdition.CLOUD, CloudPlan.TEAM, True, True),
            (DeploymentEdition.COMMUNITY, CloudPlan.SANDBOX, True, True),
            (DeploymentEdition.ENTERPRISE, CloudPlan.SANDBOX, True, True),
            (DeploymentEdition.CLOUD, CloudPlan.TEAM, False, False),
            (DeploymentEdition.COMMUNITY, CloudPlan.SANDBOX, False, False),
        ],
    )
    def test_join_respects_workspace_entitlement(
        self,
        real_service: ServiceFixture,
        sqlite_session: Session,
        edition: DeploymentEdition,
        plan: CloudPlan,
        enabled: bool,
        allowed: bool,
    ) -> None:
        service, repository, socketio = real_service
        socketio.get_session.return_value = {"user_id": "u-1", "tenant_id": "t-1"}
        sqlite_session.add(_app(app_id="wf-1", tenant_id="t-1"))
        sqlite_session.commit()

        with (
            config_overrides_context(DEPLOYMENT_EDITION=edition, ENABLE_COLLABORATION_MODE=enabled, RBAC_ENABLED=False),
            patch(
                "services.workflow_collaboration_service.FeatureService.get_workspace_plan", return_value=plan
            ) as get_plan,
        ):
            if allowed:
                result = service.authorize_and_join_workflow_room("wf-1", "sid-1", session=sqlite_session)
                assert result is not None
            else:
                with pytest.raises(WorkflowCollaborationNotEntitledError):
                    service.authorize_and_join_workflow_room("wf-1", "sid-1", session=sqlite_session)

        if edition == DeploymentEdition.CLOUD and enabled:
            get_plan.assert_called_once_with("t-1")
        else:
            get_plan.assert_not_called()
        assert bool(repository.list_sessions("wf-1")) is allowed
        assert socketio.enter_room.called is allowed
        assert socketio.start_background_task.called is allowed
        assert repository.server_heartbeat_exists("server-1") is allowed
        if not allowed:
            socketio.emit.assert_not_called()

    def test_join_does_not_create_session_when_billing_fails(
        self, real_service: ServiceFixture, sqlite_session: Session
    ) -> None:
        service, repository, socketio = real_service
        socketio.get_session.return_value = {"user_id": "u-1", "tenant_id": "t-1"}
        sqlite_session.add(_app(app_id="wf-1", tenant_id="t-1"))
        sqlite_session.commit()

        with (
            config_overrides_context(
                DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, ENABLE_COLLABORATION_MODE=True, RBAC_ENABLED=False
            ),
            patch(
                "services.workflow_collaboration_service.FeatureService.get_workspace_plan",
                side_effect=ValueError("invalid billing response"),
            ),
            pytest.raises(ValueError, match="invalid billing response"),
        ):
            service.authorize_and_join_workflow_room("wf-1", "sid-1", session=sqlite_session)

        assert repository.list_sessions("wf-1") == []
        assert not repository.server_heartbeat_exists("server-1")
        socketio.start_background_task.assert_not_called()
        socketio.enter_room.assert_not_called()
        socketio.emit.assert_not_called()

    def test_authorize_and_join_workflow_room_returns_leader_status(
        self, real_service: ServiceFixture, sqlite_session: Session
    ) -> None:
        # Arrange
        collaboration_service, repository, socketio = real_service
        socketio.get_session.return_value = {
            "user_id": "u-1",
            "username": "Jane",
            "avatar": None,
            "tenant_id": "t-1",
        }
        sqlite_session.add(_app(app_id="wf-1", tenant_id="t-1", maintainer="owner-1"))
        sqlite_session.commit()

        with (
            config_overrides_context(RBAC_ENABLED=True),
            patch(
                "services.workflow_collaboration_service.RBACService.CheckAccess.check", return_value=True
            ) as check_access,
            patch.object(collaboration_service, "get_or_set_leader", return_value="sid-1") as get_leader,
            patch.object(
                collaboration_service, "broadcast_online_users", return_value="sid-1"
            ) as broadcast_online_users,
        ):
            # Act
            result = collaboration_service.authorize_and_join_workflow_room("wf-1", "sid-1", session=sqlite_session)

        # Assert
        assert result == ("u-1", True)
        check_access.assert_called_once_with(
            "t-1",
            "u-1",
            scene=RBACPermission.APP_EDIT,
            resource_type=RBACResourceScope.APP,
            resource_id="wf-1",
        )
        session_info = repository.get_session_info("wf-1", "sid-1")
        assert session_info is not None
        assert session_info["server_id"] == "server-1"
        assert repository.server_heartbeat_exists("server-1")
        socketio.start_background_task.assert_called_once()
        get_leader.assert_called_once_with("wf-1", "sid-1")
        socketio.enter_room.assert_called_once_with("sid-1", "wf-1")
        broadcast_online_users.assert_called_once_with("wf-1", joining_sid="sid-1")
        socketio.emit.assert_called_once_with("status", {"isLeader": True}, room="sid-1")

    @pytest.mark.usefixtures("collaboration_redis")
    @pytest.mark.parametrize(
        "existing_room", ["only editor", "another tab", "legacy tab", "stale leader", "old session cleaned up"]
    )
    def test_reconnect_supersedes_only_its_previous_sid_across_workers(
        self,
        socket_servers: Callable[[], socketio.Server],
        sqlite_session: Session,
        existing_room: str,
    ) -> None:
        repository = WorkflowCollaborationRepository()
        old_server, new_server = socket_servers(), socket_servers()
        old_worker = WorkflowCollaborationService(repository, old_server, server_id="server-1")
        new_worker = WorkflowCollaborationService(repository, new_server, server_id="server-2")
        old_sid, _ = _connect_editor(old_server)
        new_sid, new_transport = _connect_editor(new_server)
        sqlite_session.add(_app(app_id="wf-1", tenant_id="t-1"))
        sqlite_session.commit()
        original = WorkflowPageResume(uuid4().hex, 1)
        expected_sids = {new_sid}
        expected_leader = new_sid
        other_tab_open = existing_room in ("another tab", "legacy tab")

        with config_overrides_context(
            DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY, ENABLE_COLLABORATION_MODE=True, RBAC_ENABLED=False
        ):
            assert old_worker.authorize_and_join_workflow_room(
                "wf-1", old_sid, session=sqlite_session, resume=original
            ) == ("u-1", True)
            if other_tab_open:
                other_sid, _ = _connect_editor(old_server)
                other_resume = WorkflowPageResume(uuid4().hex, 1) if existing_room == "another tab" else None
                assert old_worker.authorize_and_join_workflow_room(
                    "wf-1", other_sid, session=sqlite_session, resume=other_resume
                ) == ("u-1", False)
                expected_sids.add(other_sid)
                expected_leader = other_sid
            if existing_room == "stale leader":
                repository.set_leader("wf-1", "sid-expired")
            if existing_room == "old session cleaned up":
                old_worker.disconnect_session(old_sid)
                assert repository.get_session_sids("wf-1") == []

            assert new_worker.authorize_and_join_workflow_room(
                "wf-1", new_sid, session=sqlite_session, resume=WorkflowPageResume(original.page_id, 2)
            ) == ("u-1", not other_tab_open)
            assert (
                old_worker.authorize_and_join_workflow_room("wf-1", old_sid, session=sqlite_session, resume=original)
                is None
            )
            assert (
                old_worker.authorize_and_join_workflow_room(
                    "wf-1", old_sid, session=sqlite_session, resume=WorkflowPageResume(original.page_id, 2)
                )
                is None
            )

        # The local managers have no message queue, so the old worker has not
        # received the server disconnect. The shared membership still fences it.
        assert old_server.manager.is_connected(old_sid, "/")
        assert old_worker.relay_graph_event(old_sid, b"late edit") == ({"msg": "unauthorized"}, 401)
        old_worker.disconnect_session(old_sid)
        old_server.disconnect(old_sid)
        assert (
            old_worker.authorize_and_join_workflow_room("wf-1", old_sid, session=sqlite_session, resume=original)
            is None
        )
        assert set(repository.get_session_sids("wf-1")) == expected_sids
        assert repository.get_current_leader("wf-1") == expected_leader
        status = {"isLeader": False} if other_tab_open else {"isLeader": True, "requiresGraphReload": True}
        packets = [
            Packet(encoded_packet=new_transport.queue.get_nowait().data) for _ in range(new_transport.queue.qsize())
        ]
        assert [packet.data for packet in packets if isinstance(packet.data, list) and packet.data[0] == "status"] == [
            ["status", status]
        ]

    @pytest.mark.usefixtures("collaboration_redis")
    def test_page_resume_is_scoped_to_the_workflow_and_authenticated_account(
        self, socket_servers: Callable[[], socketio.Server], sqlite_session: Session
    ) -> None:
        repository = WorkflowCollaborationRepository()
        server = socket_servers()
        service = WorkflowCollaborationService(repository, server)
        original_sid, _ = _connect_editor(server)
        other_room_sid, _ = _connect_editor(server)
        other_user_sid, _ = _connect_editor(server, "u-2")
        page_id = uuid4().hex
        sqlite_session.add_all([_app(app_id="wf-1", tenant_id="t-1"), _app(app_id="wf-2", tenant_id="t-1")])
        sqlite_session.commit()
        with config_overrides_context(
            DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY, ENABLE_COLLABORATION_MODE=True, RBAC_ENABLED=False
        ):
            assert service.authorize_and_join_workflow_room(
                "wf-1", original_sid, session=sqlite_session, resume=WorkflowPageResume(page_id, 1)
            ) == ("u-1", True)
            assert service.authorize_and_join_workflow_room(
                "wf-2", other_room_sid, session=sqlite_session, resume=WorkflowPageResume(page_id, 2)
            ) == ("u-1", True)
            assert service.authorize_and_join_workflow_room(
                "wf-1", other_user_sid, session=sqlite_session, resume=WorkflowPageResume(page_id, 2)
            ) == ("u-2", False)

        assert set(repository.get_session_sids("wf-1")) == {original_sid, other_user_sid}
        assert repository.get_session_sids("wf-2") == [other_room_sid]
        assert server.manager.is_connected(original_sid, "/")

    def test_authorize_and_join_workflow_room_returns_none_when_missing_user(
        self, real_service: ServiceFixture, sqlite_session: Session
    ) -> None:
        # Arrange
        collaboration_service, _repository, socketio = real_service
        socketio.get_session.return_value = dict[str, object]()

        # Act
        result = collaboration_service.authorize_and_join_workflow_room("wf-1", "sid-1", session=sqlite_session)

        # Assert
        assert result is None

    def test_authorize_and_join_workflow_room_returns_none_when_missing_tenant(
        self, real_service: ServiceFixture, sqlite_session: Session
    ) -> None:
        collaboration_service, repository, socketio = real_service
        socketio.get_session.return_value = {"user_id": "u-1", "username": "Jane", "avatar": None}

        result = collaboration_service.authorize_and_join_workflow_room("wf-1", "sid-1", session=sqlite_session)

        assert result is None
        assert repository.list_sessions("wf-1") == []
        socketio.enter_room.assert_not_called()
        socketio.emit.assert_not_called()

    def test_authorize_and_join_workflow_room_returns_none_when_workflow_is_not_accessible(
        self, real_service: ServiceFixture, sqlite_session: Session
    ) -> None:
        collaboration_service, repository, socketio = real_service
        socketio.get_session.return_value = {
            "user_id": "u-1",
            "username": "Jane",
            "avatar": None,
            "tenant_id": "t-1",
        }
        sqlite_session.add(_app(app_id="wf-1", tenant_id="t-1", maintainer="owner-1"))
        sqlite_session.commit()

        with (
            config_overrides_context(RBAC_ENABLED=True, DEPLOYMENT_EDITION=DeploymentEdition.CLOUD),
            patch(
                "services.workflow_collaboration_service.RBACService.CheckAccess.check", return_value=False
            ) as check_access,
            patch("services.workflow_collaboration_service.FeatureService.get_workspace_plan") as get_plan,
            patch.object(collaboration_service, "get_or_set_leader") as get_leader,
            patch.object(collaboration_service, "broadcast_online_users") as broadcast_online_users,
        ):
            result = collaboration_service.authorize_and_join_workflow_room("wf-1", "sid-1", session=sqlite_session)

        assert result is None
        get_plan.assert_not_called()
        check_access.assert_called_once_with(
            "t-1",
            "u-1",
            scene=RBACPermission.APP_EDIT,
            resource_type=RBACResourceScope.APP,
            resource_id="wf-1",
        )
        assert not repository.server_heartbeat_exists("server-1")
        assert repository.list_sessions("wf-1") == []
        socketio.start_background_task.assert_not_called()
        get_leader.assert_not_called()
        socketio.enter_room.assert_not_called()
        broadcast_online_users.assert_not_called()
        socketio.emit.assert_not_called()

    def test_repr_and_save_socket_identity(self, real_service: ServiceFixture) -> None:
        collaboration_service, _repository, socketio = real_service
        user = Account(name="Jane", email="jane@example.com")
        user.id = "u-1"
        user.avatar = "avatar.png"
        tenant = Tenant(name="Tenant")
        tenant.id = "t-1"
        user._current_tenant = tenant

        assert "WorkflowCollaborationService" in repr(collaboration_service)

        collaboration_service.save_socket_identity("sid-1", user)

        socketio.save_session.assert_called_once_with(
            "sid-1",
            {"user_id": "u-1", "username": "Jane", "avatar": "avatar.png", "tenant_id": "t-1"},
        )

    def test_can_access_workflow_uses_session(self, real_service: ServiceFixture, sqlite_session: Session) -> None:
        collaboration_service, _repository, _socketio = real_service
        sqlite_session.add_all(
            [
                _app(app_id="wf-1", tenant_id="tenant-1"),
                _app(app_id="wf-other", tenant_id="tenant-other"),
            ]
        )
        sqlite_session.commit()

        with config_overrides_context(RBAC_ENABLED=False):
            result = collaboration_service._can_access_workflow("wf-1", "tenant-1", "user-1", session=sqlite_session)

            assert result is True
            assert (
                collaboration_service._can_access_workflow("wf-1", "tenant-other", "user-1", session=sqlite_session)
                is False
            )
            assert (
                collaboration_service._can_access_workflow("wf-other", "tenant-other", "user-1", session=sqlite_session)
                is True
            )

    def test_can_access_workflow_allows_maintainer_without_rbac_call(
        self, real_service: ServiceFixture, sqlite_session: Session
    ) -> None:
        collaboration_service, _repository, _socketio = real_service
        sqlite_session.add(_app(app_id="wf-1", tenant_id="tenant-1", maintainer="owner-1"))
        sqlite_session.commit()

        with (
            config_overrides_context(RBAC_ENABLED=True),
            patch("services.workflow_collaboration_service.RBACService.CheckAccess.check") as check_access,
        ):
            result = collaboration_service._can_access_workflow("wf-1", "tenant-1", "owner-1", session=sqlite_session)

        assert result is True
        check_access.assert_not_called()

    def test_authorize_and_join_rejects_disabled_member_without_calling_billing(
        self, real_service: ServiceFixture, sqlite_session: Session
    ) -> None:
        service, repository, socketio = real_service
        socketio.get_session.return_value = {"user_id": "u-disabled", "tenant_id": "t-1"}
        sqlite_session.add_all(
            [
                _app(app_id="wf-1", tenant_id="t-1"),
                _membership(tenant_id="t-1", account_id="u-disabled", status=TenantAccountJoinStatus.DISABLED),
            ]
        )
        sqlite_session.commit()

        with (
            config_overrides_context(
                DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, ENABLE_COLLABORATION_MODE=True, RBAC_ENABLED=False
            ),
            patch("services.workflow_collaboration_service.FeatureService.get_workspace_plan") as get_plan,
            pytest.raises(WorkflowCollaborationMemberDisabledError),
        ):
            service.authorize_and_join_workflow_room("wf-1", "sid-1", session=sqlite_session)

        get_plan.assert_not_called()
        assert repository.list_sessions("wf-1") == []
        socketio.enter_room.assert_not_called()
        socketio.emit.assert_not_called()

    def test_relay_collaboration_event_unauthorized(self, real_service: ServiceFixture) -> None:
        # Arrange
        collaboration_service, repository, _socketio = real_service
        assert repository.get_sid_mapping("sid-1") is None

        # Act
        result = collaboration_service.relay_collaboration_event("sid-1", {})

        # Assert
        assert result == ({"msg": "unauthorized"}, 401)

    def test_relay_collaboration_event_emits_update(self, real_service: ServiceFixture) -> None:
        # Arrange
        collaboration_service, repository, socketio = real_service
        seed_session(repository, "sid-1")
        repository.set_leader("wf-1", "sid-1")
        payload = {"type": "mouse_move", "data": {"x": 1}, "timestamp": 123}

        # Act
        result = collaboration_service.relay_collaboration_event("sid-1", payload)

        # Assert
        assert result == ({"msg": "event_broadcasted"}, 200)
        socketio.emit.assert_called_once_with(
            "collaboration_update",
            {"type": "mouse_move", "userId": "u-1", "data": {"x": 1}, "timestamp": 123},
            room="wf-1",
            skip_sid="sid-1",
        )

    def test_relay_collaboration_event_requires_event_type(self, real_service: ServiceFixture) -> None:
        collaboration_service, repository, _socketio = real_service
        seed_session(repository, "sid-1")
        repository.set_leader("wf-1", "sid-1")

        result = collaboration_service.relay_collaboration_event("sid-1", {"data": {"x": 1}})

        assert result == ({"msg": "invalid event type"}, 400)

    def test_relay_collaboration_event_graph_resync_request_forwards_to_active_leader(
        self, real_service: ServiceFixture
    ) -> None:
        collaboration_service, repository, socketio = real_service
        seed_session(repository, "sid-1")
        repository.set_leader("wf-1", "sid-leader")
        payload = {"type": "graph_resync_request", "data": {"reason": "reconnect"}, "timestamp": 123}

        with (
            patch.object(collaboration_service, "refresh_session_state"),
            patch.object(collaboration_service, "is_session_active", return_value=True),
        ):
            result = collaboration_service.relay_collaboration_event("sid-1", payload)

        assert result == ({"msg": "graph_resync_request_forwarded"}, 200)
        socketio.emit.assert_called_once_with(
            "collaboration_update",
            {
                "type": "graph_resync_request",
                "userId": "u-1",
                "data": {"reason": "reconnect"},
                "timestamp": 123,
            },
            to="sid-leader",
        )
        assert repository.get_current_leader("wf-1") == "sid-leader"

    def test_relay_collaboration_event_graph_resync_request_reelects_when_leader_is_inactive(
        self, real_service: ServiceFixture
    ) -> None:
        collaboration_service, repository, socketio = real_service
        seed_session(repository, "sid-1")
        repository.set_leader("wf-1", "sid-old")
        payload = {"type": "graph_resync_request", "data": None, "timestamp": 123}

        with (
            patch.object(collaboration_service, "refresh_session_state"),
            patch.object(collaboration_service, "is_session_active", return_value=False),
            patch.object(collaboration_service, "_select_graph_leader", return_value="sid-1") as select_leader,
            patch.object(collaboration_service, "broadcast_leader_change") as broadcast_leader_change,
        ):
            result = collaboration_service.relay_collaboration_event("sid-1", payload)

        assert result == ({"msg": "graph_resync_request_forwarded"}, 200)
        select_leader.assert_called_once_with("wf-1", preferred_sid="sid-1")
        assert repository.get_current_leader("wf-1") == "sid-1"
        broadcast_leader_change.assert_called_once_with("wf-1", "sid-1")
        socketio.emit.assert_called_once_with(
            "collaboration_update",
            {"type": "graph_resync_request", "userId": "u-1", "data": None, "timestamp": 123},
            to="sid-1",
        )

    def test_relay_collaboration_event_graph_resync_request_returns_503_without_active_leader(
        self, real_service: ServiceFixture
    ) -> None:
        collaboration_service, repository, socketio = real_service
        seed_session(repository, "sid-1")
        repository.set_leader("wf-1", "sid-old")
        payload = {"type": "graph_resync_request", "data": None, "timestamp": 123}

        with (
            patch.object(collaboration_service, "refresh_session_state"),
            patch.object(collaboration_service, "is_session_active", return_value=False),
            patch.object(collaboration_service, "_select_graph_leader", return_value=None),
        ):
            result = collaboration_service.relay_collaboration_event("sid-1", payload)

        assert result == ({"msg": "no_active_leader"}, 503)
        assert repository.get_current_leader("wf-1") is None
        socketio.emit.assert_not_called()

    @pytest.mark.parametrize(
        ("graph_active", "sequence"),
        [
            ("false", 1),
            (0, 1),
            (None, 1),
            (False, True),
            (False, -1),
            (False, "1"),
            (False, None),
        ],
    )
    def test_relay_collaboration_event_rejects_invalid_graph_view_state(
        self,
        real_service: ServiceFixture,
        graph_active: object,
        sequence: object,
    ) -> None:
        collaboration_service, repository, _socketio = real_service
        seed_session(repository, "sid-1")
        payload = {
            "type": "graph_view_state",
            "data": {"graphActive": graph_active, "sequence": sequence},
            "timestamp": 123,
        }

        with patch.object(collaboration_service, "refresh_session_state"):
            result = collaboration_service.relay_collaboration_event("sid-1", payload)

        assert result == ({"msg": "invalid graph_view_state"}, 400)
        session_info = repository.get_session_info("wf-1", "sid-1")
        assert session_info is not None
        assert "graph_active" not in session_info

    def test_relay_collaboration_event_requires_sync_request_id(self, real_service: ServiceFixture) -> None:
        collaboration_service, repository, socketio = real_service
        seed_session(repository, "sid-1")

        with patch.object(collaboration_service, "refresh_session_state"):
            result = collaboration_service.relay_collaboration_event(
                "sid-1", {"type": "sync_request", "data": {"requestId": " "}, "timestamp": 123}
            )

        assert result == ({"msg": "invalid sync_request"}, 400)
        socketio.call.assert_not_called()

    def test_relay_collaboration_event_sync_request_forwards_to_active_leader(
        self, real_service: ServiceFixture
    ) -> None:
        collaboration_service, repository, socketio = real_service
        seed_session(repository, "sid-1")
        repository.set_leader("wf-1", "sid-leader")
        repository.set_session_info(
            "wf-1",
            {
                "user_id": "u-2",
                "username": "B",
                "avatar": None,
                "sid": "sid-leader",
                "connected_at": 1,
                "graph_active": True,
            },
        )
        socketio.call.return_value = {"success": True, "hash": "hash-2", "updatedAt": 456}
        payload = {
            "type": "sync_request",
            "data": {"reason": "join", "requestId": "req-1"},
            "timestamp": 123,
        }

        with (
            patch.object(collaboration_service, "refresh_session_state"),
            patch.object(collaboration_service, "is_session_active", return_value=True),
        ):
            result = collaboration_service.relay_collaboration_event("sid-1", payload)

        assert result == (
            {
                "msg": "workflow_synced",
                "requestId": "req-1",
                "success": True,
                "hash": "hash-2",
                "updatedAt": 456,
            },
            200,
        )
        socketio.call.assert_called_once_with(
            "collaboration_update",
            {
                "type": "sync_request",
                "userId": "u-1",
                "data": {"reason": "join", "requestId": "req-1"},
                "timestamp": 123,
            },
            to="sid-leader",
            timeout=SYNC_REQUEST_TIMEOUT_SECONDS,
        )
        assert repository.get_current_leader("wf-1") == "sid-leader"

    def test_relay_collaboration_event_sync_request_returns_target_failure(self, real_service: ServiceFixture) -> None:
        collaboration_service, repository, socketio = real_service
        seed_session(repository, "sid-1")
        repository.set_leader("wf-1", "sid-leader")
        repository.set_session_info(
            "wf-1",
            {
                "user_id": "u-2",
                "username": "B",
                "avatar": None,
                "sid": "sid-leader",
                "connected_at": 1,
                "graph_active": True,
            },
        )
        socketio.call.return_value = {"success": False, "error": "draft_workflow_not_sync"}
        payload = {"type": "sync_request", "data": {"requestId": "req-1"}, "timestamp": 123}

        with (
            patch.object(collaboration_service, "refresh_session_state"),
            patch.object(collaboration_service, "is_session_active", return_value=True),
        ):
            result = collaboration_service.relay_collaboration_event("sid-1", payload)

        assert result == (
            {
                "msg": "workflow_sync_failed",
                "requestId": "req-1",
                "success": False,
                "error": "draft_workflow_not_sync",
            },
            502,
        )

    def test_relay_collaboration_event_sync_request_returns_timeout(self, real_service: ServiceFixture) -> None:
        collaboration_service, repository, socketio = real_service
        seed_session(repository, "sid-1")
        repository.set_leader("wf-1", "sid-leader")
        repository.set_session_info(
            "wf-1",
            {
                "user_id": "u-2",
                "username": "B",
                "avatar": None,
                "sid": "sid-leader",
                "connected_at": 1,
                "graph_active": True,
            },
        )
        socketio.call.side_effect = SocketIOTimeoutError()
        payload = {"type": "sync_request", "data": {"requestId": "req-1"}, "timestamp": 123}

        with (
            patch.object(collaboration_service, "refresh_session_state"),
            patch.object(collaboration_service, "is_session_active", return_value=True),
        ):
            result = collaboration_service.relay_collaboration_event("sid-1", payload)

        assert result == ({"msg": "sync_request_timeout", "requestId": "req-1"}, 504)

    @pytest.mark.parametrize(
        "target_result",
        [
            None,
            {"success": "true", "hash": "hash-2", "updatedAt": 456},
            {"success": True, "hash": "", "updatedAt": 456},
            {"success": True, "hash": "hash-2", "updatedAt": True},
        ],
    )
    def test_relay_collaboration_event_sync_request_rejects_invalid_target_response(
        self, real_service: ServiceFixture, target_result: object
    ) -> None:
        collaboration_service, repository, socketio = real_service
        seed_session(repository, "sid-1")
        repository.set_leader("wf-1", "sid-leader")
        repository.set_session_info(
            "wf-1",
            {
                "user_id": "u-2",
                "username": "B",
                "avatar": None,
                "sid": "sid-leader",
                "connected_at": 1,
                "graph_active": True,
            },
        )
        socketio.call.return_value = target_result
        payload = {"type": "sync_request", "data": {"requestId": "req-1"}, "timestamp": 123}

        with (
            patch.object(collaboration_service, "refresh_session_state"),
            patch.object(collaboration_service, "is_session_active", return_value=True),
        ):
            result = collaboration_service.relay_collaboration_event("sid-1", payload)

        assert result[1] == 502

    def test_relay_collaboration_event_sync_request_reroutes_from_hidden_leader(
        self, real_service: ServiceFixture
    ) -> None:
        # Leader is connected but its tab is hidden; the visible requester takes over.
        collaboration_service, repository, socketio = real_service
        seed_session(repository, "sid-1")
        repository.set_leader("wf-1", "sid-leader")
        repository.set_session_info(
            "wf-1",
            {
                "user_id": "u-2",
                "username": "B",
                "avatar": None,
                "sid": "sid-leader",
                "connected_at": 1,
                "graph_active": False,
            },
        )
        seed_sessions(
            repository,
            [
                {
                    "user_id": "u-2",
                    "username": "B",
                    "avatar": None,
                    "sid": "sid-leader",
                    "connected_at": 1,
                    "graph_active": False,
                },
                {
                    "user_id": "u-1",
                    "username": "A",
                    "avatar": None,
                    "sid": "sid-1",
                    "connected_at": 2,
                    "graph_active": True,
                },
            ],
        )
        socketio.call.return_value = {"success": True, "hash": "hash-2", "updatedAt": 456}
        payload = {
            "type": "sync_request",
            "data": {"reason": "edit", "requestId": "req-1"},
            "timestamp": 123,
        }

        with (
            patch.object(collaboration_service, "refresh_session_state"),
            patch.object(collaboration_service, "broadcast_leader_change") as broadcast_leader_change,
            patch.object(collaboration_service, "is_session_active", return_value=True),
        ):
            result = collaboration_service.relay_collaboration_event("sid-1", payload)

        assert result[1] == 200
        assert result[0]["success"] is True
        assert repository.get_current_leader("wf-1") == "sid-1"
        broadcast_leader_change.assert_called_once_with("wf-1", "sid-1")
        socketio.call.assert_called_once_with(
            "collaboration_update",
            {
                "type": "sync_request",
                "userId": "u-1",
                "data": {"reason": "edit", "requestId": "req-1"},
                "timestamp": 123,
            },
            to="sid-1",
            timeout=SYNC_REQUEST_TIMEOUT_SECONDS,
        )

    def test_relay_collaboration_event_sync_request_all_hidden_falls_back_to_requester(
        self, real_service: ServiceFixture
    ) -> None:
        # Every tab hidden: the requester still becomes leader so the save is not dropped.
        collaboration_service, repository, socketio = real_service
        seed_session(repository, "sid-1")
        repository.set_leader("wf-1", "sid-leader")
        repository.set_session_info(
            "wf-1",
            {
                "user_id": "u-2",
                "username": "B",
                "avatar": None,
                "sid": "sid-leader",
                "connected_at": 1,
                "graph_active": False,
            },
        )
        seed_sessions(
            repository,
            [
                {
                    "user_id": "u-2",
                    "username": "B",
                    "avatar": None,
                    "sid": "sid-leader",
                    "connected_at": 1,
                    "graph_active": False,
                },
                {
                    "user_id": "u-1",
                    "username": "A",
                    "avatar": None,
                    "sid": "sid-1",
                    "connected_at": 2,
                    "graph_active": False,
                },
            ],
        )
        socketio.call.return_value = {"success": True, "hash": "hash-2", "updatedAt": 456}
        payload = {
            "type": "sync_request",
            "data": {"reason": "edit", "requestId": "req-1"},
            "timestamp": 123,
        }

        with (
            patch.object(collaboration_service, "refresh_session_state"),
            patch.object(collaboration_service, "broadcast_leader_change") as broadcast_leader_change,
            patch.object(collaboration_service, "is_session_active", return_value=True),
        ):
            result = collaboration_service.relay_collaboration_event("sid-1", payload)

        assert result[1] == 200
        assert result[0]["success"] is True
        assert repository.get_current_leader("wf-1") == "sid-1"
        broadcast_leader_change.assert_called_once_with("wf-1", "sid-1")
        socketio.call.assert_called_once_with(
            "collaboration_update",
            {
                "type": "sync_request",
                "userId": "u-1",
                "data": {"reason": "edit", "requestId": "req-1"},
                "timestamp": 123,
            },
            to="sid-1",
            timeout=SYNC_REQUEST_TIMEOUT_SECONDS,
        )

    def test_relay_collaboration_event_graph_view_state_updates_without_broadcast(
        self, real_service: ServiceFixture
    ) -> None:
        collaboration_service, repository, socketio = real_service
        seed_session(repository, "sid-1")
        repository.set_leader("wf-1", "sid-other")
        payload = {
            "type": "graph_view_state",
            "data": {"graphActive": False, "sequence": 3},
            "timestamp": 123,
        }

        with patch.object(collaboration_service, "refresh_session_state"):
            result = collaboration_service.relay_collaboration_event("sid-1", payload)

        assert result == ({"msg": "graph_view_state_updated"}, 200)
        session_info = repository.get_session_info("wf-1", "sid-1")
        assert session_info is not None
        assert session_info["graph_active"] is False
        socketio.emit.assert_not_called()
        assert repository.get_current_leader("wf-1") == "sid-other"

    def test_graph_view_state_serializes_visibility_write_with_leader_demotion(
        self, real_service: ServiceFixture
    ) -> None:
        collaboration_service, repository, _socketio = real_service
        seed_session(repository, "sid-1")
        events: list[str] = []

        @contextmanager
        def graph_view_lock() -> Generator[None]:
            events.append("lock_enter")
            yield
            events.append("lock_exit")

        update_visibility = repository.update_session_graph_active

        def record_visibility(workflow_id: str, sid: str, active: bool, sequence: int) -> bool:
            events.append("visibility_write")
            return update_visibility(workflow_id, sid, active, sequence)

        payload = {
            "type": "graph_view_state",
            "data": {"graphActive": False, "sequence": 4},
            "timestamp": 123,
        }

        with (
            patch.object(repository, "room_state_lock", return_value=graph_view_lock()),
            patch.object(repository, "update_session_graph_active", side_effect=record_visibility),
            patch.object(collaboration_service, "refresh_session_state"),
            patch.object(
                collaboration_service,
                "_demote_leader_if_hidden",
                side_effect=lambda *_args: events.append("leader_demotion"),
            ),
        ):
            result = collaboration_service.relay_collaboration_event("sid-1", payload)

        assert result == ({"msg": "graph_view_state_updated"}, 200)
        assert events == ["lock_enter", "visibility_write", "leader_demotion", "lock_exit"]

    def test_relay_collaboration_event_graph_view_state_ignores_stale_update_without_demotion(
        self, real_service: ServiceFixture
    ) -> None:
        collaboration_service, repository, _socketio = real_service
        seed_session(repository, "sid-1")
        assert repository.update_session_graph_active("wf-1", "sid-1", True, 3)
        payload = {
            "type": "graph_view_state",
            "data": {"graphActive": False, "sequence": 2},
            "timestamp": 123,
        }

        with (
            patch.object(collaboration_service, "refresh_session_state"),
            patch.object(collaboration_service, "_demote_leader_if_hidden") as demote_leader,
        ):
            result = collaboration_service.relay_collaboration_event("sid-1", payload)

        assert result == ({"msg": "graph_view_state_ignored"}, 200)
        session_info = repository.get_session_info("wf-1", "sid-1")
        assert session_info is not None
        assert session_info["graph_active"] is True
        demote_leader.assert_not_called()

    def test_relay_collaboration_event_graph_view_state_demotes_hidden_leader(
        self, real_service: ServiceFixture
    ) -> None:
        collaboration_service, repository, _socketio = real_service
        seed_session(repository, "sid-1")
        repository.set_leader("wf-1", "sid-1")
        seed_sessions(
            repository,
            [
                {
                    "user_id": "u-1",
                    "username": "A",
                    "avatar": None,
                    "sid": "sid-1",
                    "connected_at": 1,
                    "graph_active": False,
                },
                {
                    "user_id": "u-2",
                    "username": "B",
                    "avatar": None,
                    "sid": "sid-2",
                    "connected_at": 2,
                    "graph_active": True,
                },
            ],
        )
        payload = {
            "type": "graph_view_state",
            "data": {"graphActive": False, "sequence": 3},
            "timestamp": 123,
        }

        with (
            patch.object(collaboration_service, "refresh_session_state"),
            patch.object(collaboration_service, "broadcast_leader_change") as broadcast_leader_change,
            patch.object(collaboration_service, "is_session_active", return_value=True),
        ):
            result = collaboration_service.relay_collaboration_event("sid-1", payload)

        assert result == ({"msg": "graph_view_state_updated"}, 200)
        session_info = repository.get_session_info("wf-1", "sid-1")
        assert session_info is not None
        assert session_info["graph_active"] is False
        assert repository.get_current_leader("wf-1") == "sid-2"
        broadcast_leader_change.assert_called_once_with("wf-1", "sid-2")

    def test_relay_collaboration_event_graph_view_state_keeps_leader_when_all_hidden(
        self, real_service: ServiceFixture
    ) -> None:
        collaboration_service, repository, _socketio = real_service
        seed_session(repository, "sid-1")
        repository.set_leader("wf-1", "sid-1")
        seed_sessions(
            repository,
            [
                {
                    "user_id": "u-1",
                    "username": "A",
                    "avatar": None,
                    "sid": "sid-1",
                    "connected_at": 1,
                    "graph_active": False,
                },
            ],
        )
        payload = {
            "type": "graph_view_state",
            "data": {"graphActive": False, "sequence": 3},
            "timestamp": 123,
        }

        with (
            patch.object(collaboration_service, "refresh_session_state"),
            patch.object(collaboration_service, "broadcast_leader_change") as broadcast_leader_change,
            patch.object(collaboration_service, "is_session_active", return_value=True),
        ):
            result = collaboration_service.relay_collaboration_event("sid-1", payload)

        assert result == ({"msg": "graph_view_state_updated"}, 200)
        assert repository.get_current_leader("wf-1") == "sid-1"
        broadcast_leader_change.assert_not_called()

    def test_relay_collaboration_event_graph_view_state_non_leader_no_demotion(
        self, real_service: ServiceFixture
    ) -> None:
        collaboration_service, repository, _socketio = real_service
        seed_session(repository, "sid-1")
        repository.set_leader("wf-1", "sid-leader")
        payload = {
            "type": "graph_view_state",
            "data": {"graphActive": False, "sequence": 3},
            "timestamp": 123,
        }

        with (
            patch.object(collaboration_service, "refresh_session_state"),
            patch.object(collaboration_service, "broadcast_leader_change") as broadcast_leader_change,
        ):
            result = collaboration_service.relay_collaboration_event("sid-1", payload)

        assert result == ({"msg": "graph_view_state_updated"}, 200)
        session_info = repository.get_session_info("wf-1", "sid-1")
        assert session_info is not None
        assert session_info["graph_active"] is False
        assert repository.get_current_leader("wf-1") == "sid-leader"
        broadcast_leader_change.assert_not_called()

    def test_relay_collaboration_event_sync_request_reelects_active_leader(self, real_service: ServiceFixture) -> None:
        collaboration_service, repository, socketio = real_service
        seed_session(repository, "sid-2")
        repository.set_leader("wf-1", "sid-old")
        seed_sessions(
            repository,
            [
                {
                    "user_id": "u-2",
                    "username": "B",
                    "avatar": None,
                    "sid": "sid-2",
                    "connected_at": 1,
                    "graph_active": True,
                },
                {
                    "user_id": "u-3",
                    "username": "C",
                    "avatar": None,
                    "sid": "sid-3",
                    "connected_at": 2,
                    "graph_active": True,
                },
            ],
        )
        socketio.call.return_value = {"success": True, "hash": "hash-2", "updatedAt": 456}
        payload = {
            "type": "sync_request",
            "data": {"reason": "join", "requestId": "req-1"},
            "timestamp": 123,
        }

        def _is_session_active(_workflow_id: str, session_sid: str) -> bool:
            return session_sid != "sid-old"

        with (
            patch.object(collaboration_service, "refresh_session_state"),
            patch.object(collaboration_service, "broadcast_leader_change") as broadcast_leader_change,
            patch.object(collaboration_service, "is_session_active", side_effect=_is_session_active),
        ):
            result = collaboration_service.relay_collaboration_event("sid-2", payload)

        assert result[1] == 200
        assert result[0]["success"] is True
        assert repository.get_current_leader("wf-1") == "sid-2"
        broadcast_leader_change.assert_called_once_with("wf-1", "sid-2")
        socketio.call.assert_called_once_with(
            "collaboration_update",
            {
                "type": "sync_request",
                "userId": "u-2",
                "data": {"reason": "join", "requestId": "req-1"},
                "timestamp": 123,
            },
            to="sid-2",
            timeout=SYNC_REQUEST_TIMEOUT_SECONDS,
        )

    def test_relay_collaboration_event_sync_request_returns_when_no_active_leader(
        self, real_service: ServiceFixture
    ) -> None:
        collaboration_service, repository, socketio = real_service
        seed_session(repository, "sid-2")
        repository.set_leader("wf-1", "sid-old")
        seed_sessions(repository, [])
        payload = {
            "type": "sync_request",
            "data": {"reason": "join", "requestId": "req-1"},
            "timestamp": 123,
        }

        with (
            patch.object(collaboration_service, "refresh_session_state"),
            patch.object(collaboration_service, "is_session_active", return_value=False),
        ):
            result = collaboration_service.relay_collaboration_event("sid-2", payload)

        assert result == ({"msg": "no_active_leader", "requestId": "req-1"}, 503)
        assert repository.get_current_leader("wf-1") is None
        socketio.call.assert_not_called()

    def test_relay_graph_event_unauthorized(self, real_service: ServiceFixture) -> None:
        # Arrange
        collaboration_service, repository, _socketio = real_service
        assert repository.get_sid_mapping("sid-1") is None

        # Act
        result = collaboration_service.relay_graph_event("sid-1", {"nodes": []})

        # Assert
        assert result == ({"msg": "unauthorized"}, 401)

    def test_disconnect_session_no_mapping(self, real_service: ServiceFixture) -> None:
        # Arrange
        collaboration_service, repository, _socketio = real_service
        assert repository.get_sid_mapping("sid-1") is None

        # Act
        collaboration_service.disconnect_session("sid-1")

        # Assert
        assert repository.list_sessions("wf-1") == []

    def test_disconnect_session_cleans_up(self, real_service: ServiceFixture) -> None:
        # Arrange
        collaboration_service, repository, _socketio = real_service
        seed_session(repository, "sid-1")

        with (
            patch.object(collaboration_service, "handle_leader_disconnect") as handle_leader_disconnect,
            patch.object(collaboration_service, "broadcast_online_users") as broadcast_online_users,
        ):
            # Act
            collaboration_service.disconnect_session("sid-1")

        # Assert
        assert not repository.session_exists("wf-1", "sid-1")
        assert repository.get_sid_mapping("sid-1") is None
        handle_leader_disconnect.assert_called_once_with("wf-1", "sid-1")
        broadcast_online_users.assert_called_once_with("wf-1")

    def test_get_or_set_leader_returns_active_leader(self, real_service: ServiceFixture) -> None:
        # Arrange
        collaboration_service, repository, _socketio = real_service
        repository.set_leader("wf-1", "sid-1")

        with patch.object(collaboration_service, "is_session_active", return_value=True):
            # Act
            result = collaboration_service.get_or_set_leader("wf-1", "sid-2")

        # Assert
        assert result == "sid-1"
        assert repository.get_current_leader("wf-1") == "sid-1"

    def test_get_or_set_leader_replaces_dead_leader(self, real_service: ServiceFixture) -> None:
        # Arrange
        collaboration_service, repository, _socketio = real_service
        repository.set_leader("wf-1", "sid-1")
        seed_sessions(
            repository,
            [
                {
                    "user_id": "u-2",
                    "username": "B",
                    "avatar": None,
                    "sid": "sid-2",
                    "connected_at": 1,
                    "graph_active": True,
                }
            ],
        )

        with (
            patch.object(collaboration_service, "is_session_active", side_effect=lambda _wf, sid: sid != "sid-1"),
            patch.object(collaboration_service, "broadcast_leader_change") as broadcast_leader_change,
        ):
            # Act
            result = collaboration_service.get_or_set_leader("wf-1", "sid-2")

        # Assert
        assert result == "sid-2"
        assert not repository.session_exists("wf-1", "sid-1")
        broadcast_leader_change.assert_called_once_with("wf-1", "sid-2", skip_sid="sid-2")

        assert repository.get_current_leader("wf-1") == "sid-2"

    def test_get_or_set_leader_falls_back_to_existing(self, real_service: ServiceFixture) -> None:
        # Arrange
        collaboration_service, repository, _socketio = real_service
        set_if_absent = repository.set_leader_if_absent

        def competing_leader(workflow_id: str, sid: str) -> bool:
            repository.set_leader(workflow_id, "sid-3")
            return set_if_absent(workflow_id, sid)

        seed_sessions(
            repository,
            [
                {
                    "user_id": "u-2",
                    "username": "B",
                    "avatar": None,
                    "sid": "sid-2",
                    "connected_at": 1,
                    "graph_active": True,
                }
            ],
        )

        # Act
        with patch.object(repository, "set_leader_if_absent", side_effect=competing_leader):
            result = collaboration_service.get_or_set_leader("wf-1", "sid-2")

        # Assert
        assert result == "sid-3"

    def test_get_or_set_leader_returns_sid_when_leader_still_missing(self, real_service: ServiceFixture) -> None:
        collaboration_service, repository, _socketio = real_service
        set_if_absent = repository.set_leader_if_absent

        def disappearing_leader(workflow_id: str, sid: str) -> bool:
            repository.set_leader(workflow_id, "sid-3")
            acquired = set_if_absent(workflow_id, sid)
            repository.delete_leader(workflow_id)
            return acquired

        with patch.object(repository, "set_leader_if_absent", side_effect=disappearing_leader):
            result = collaboration_service.get_or_set_leader("wf-1", "sid-2")

        assert result == "sid-2"

    def test_handle_leader_disconnect_elects_new(self, real_service: ServiceFixture) -> None:
        # Arrange
        collaboration_service, repository, _socketio = real_service
        repository.set_leader("wf-1", "sid-1")
        seed_sessions(
            repository,
            [
                {
                    "user_id": "u-2",
                    "username": "B",
                    "avatar": None,
                    "sid": "sid-2",
                    "connected_at": 1,
                    "graph_active": True,
                }
            ],
        )

        with (
            patch.object(collaboration_service, "is_session_active", return_value=True),
            patch.object(collaboration_service, "broadcast_leader_change") as broadcast_leader_change,
        ):
            # Act
            collaboration_service.handle_leader_disconnect("wf-1", "sid-1")

        # Assert
        assert repository.get_current_leader("wf-1") == "sid-2"
        broadcast_leader_change.assert_called_once_with("wf-1", "sid-2", skip_sid=None)

    def test_handle_leader_disconnect_clears_when_empty(self, real_service: ServiceFixture) -> None:
        # Arrange
        collaboration_service, repository, _socketio = real_service
        repository.set_leader("wf-1", "sid-1")
        seed_sessions(repository, [])

        # Act
        collaboration_service.handle_leader_disconnect("wf-1", "sid-1")

        # Assert

        assert repository.get_current_leader("wf-1") is None

    def test_handle_leader_disconnect_ignores_non_leader_or_missing_leader(self, real_service: ServiceFixture) -> None:
        collaboration_service, repository, _socketio = real_service

        assert repository.get_current_leader("wf-1") is None
        collaboration_service.handle_leader_disconnect("wf-1", "sid-1")

        repository.set_leader("wf-1", "sid-leader")
        collaboration_service.handle_leader_disconnect("wf-1", "sid-other")

        assert repository.get_current_leader("wf-1") == "sid-leader"

    def test_broadcast_leader_change_logs_emit_errors(
        self,
        real_service: ServiceFixture,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        collaboration_service, repository, socketio = real_service
        seed_session(repository, "sid-1")
        seed_session(repository, "sid-2")
        socketio.emit.side_effect = [RuntimeError("boom"), None]

        with caplog.at_level(logging.ERROR):
            collaboration_service.broadcast_leader_change("wf-1", "sid-2")

        error_records = [record for record in caplog.records if record.levelno == logging.ERROR]
        assert len(error_records) == 1
        assert "Failed to emit leader status to session sid-1" in error_records[0].getMessage()

    def test_broadcast_online_users_sorts_and_emits(self, real_service: ServiceFixture) -> None:
        # Arrange
        collaboration_service, repository, socketio = real_service
        seed_sessions(
            repository,
            [
                {"user_id": "u-1", "username": "A", "avatar": None, "sid": "sid-1", "connected_at": 3},
                {"user_id": "u-2", "username": "B", "avatar": None, "sid": "sid-2", "connected_at": 1},
            ],
        )
        repository.set_leader("wf-1", "sid-1")

        with patch.object(collaboration_service, "is_session_active", return_value=True):
            # Act
            collaboration_service.broadcast_online_users("wf-1")

        # Assert
        socketio.emit.assert_called_once_with(
            "online_users",
            {
                "workflow_id": "wf-1",
                "users": [
                    {"user_id": "u-2", "username": "B", "avatar": None, "sid": "sid-2", "connected_at": 1},
                    {"user_id": "u-1", "username": "A", "avatar": None, "sid": "sid-1", "connected_at": 3},
                ],
                "leader": "sid-1",
            },
            room="wf-1",
        )

    def test_online_user_avatars_use_current_profiles_for_active_room_sessions(
        self, real_service: ServiceFixture, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        service, repository, socketio = real_service
        stale_avatar_id, owner_avatar_id, assigned_later_avatar_id = (str(uuid4()) for _ in range(3))
        owner_id, assigned_later_id, other_id, outside_id = (str(uuid4()) for _ in range(4))
        with sqlite_session_factory.begin() as session:
            owner = make_account(account_id=owner_id, email="owner@example.com")
            owner.avatar = owner_avatar_id
            assigned_later = make_account(account_id=assigned_later_id, email="later@example.com")
            assigned_later.avatar = assigned_later_avatar_id
            other = make_account(account_id=other_id, email="other@example.com")
            other.avatar = stale_avatar_id
            outside = make_account(account_id=outside_id, email="outside@example.com")
            outside.avatar = "https://example.com/other-avatar.png"
            session.add_all(
                [
                    owner,
                    assigned_later,
                    other,
                    outside,
                    make_upload_file(
                        file_id=stale_avatar_id, created_by=owner_id, extension="png", mime_type="image/png"
                    ),
                    make_upload_file(
                        file_id=owner_avatar_id, created_by=owner_id, extension="png", mime_type="image/png"
                    ),
                    make_upload_file(
                        file_id=assigned_later_avatar_id,
                        created_by=assigned_later_id,
                        extension="png",
                        mime_type="image/png",
                    ),
                ]
            )
        avatar_service = AccountAvatarService(
            avatars=SQLAlchemyAccountRepository(session_factory=sqlite_session_factory),
            sign_file_url=file_helpers.get_signed_file_url,
            console_api_url="https://console.example.com",
        )
        seed_session(repository, "viewer")
        seed_sessions(
            repository,
            [
                {
                    "sid": "owner",
                    "user_id": owner_id,
                    "username": "Owner",
                    "avatar": stale_avatar_id,
                    "connected_at": 1,
                },
                {
                    "sid": "assigned-later",
                    "user_id": assigned_later_id,
                    "username": "Later",
                    "avatar": None,
                    "connected_at": 1,
                },
                {
                    "sid": "unowned",
                    "user_id": other_id,
                    "username": "Other",
                    "avatar": stale_avatar_id,
                    "connected_at": 1,
                },
                {"sid": "invalid", "user_id": "invalid", "username": "Invalid", "avatar": "invalid", "connected_at": 1},
                {
                    "sid": "offline",
                    "user_id": owner_id,
                    "username": "Owner",
                    "avatar": stale_avatar_id,
                    "connected_at": 1,
                },
            ],
        )
        repository.set_session_info(
            "other-room",
            {
                "sid": "outside",
                "user_id": outside_id,
                "username": "Outside",
                "avatar": None,
                "connected_at": 1,
            },
        )
        socketio.manager.is_connected.side_effect = lambda sid, _namespace: sid != "offline"

        assert service.get_online_user_avatars("unjoined", avatar_service=avatar_service) == {}
        assert service.get_online_user_avatars("outside", avatar_service=avatar_service) == {
            "outside": "https://example.com/other-avatar.png"
        }
        assert service.get_online_user_avatars("viewer", avatar_service=avatar_service) == {
            "owner": f"https://console.example.com/console/api/accounts/{owner_id}/avatars/{owner_avatar_id}",
            "assigned-later": (
                "https://console.example.com/console/api/accounts/"
                f"{assigned_later_id}/avatars/{assigned_later_avatar_id}"
            ),
        }

    def test_broadcast_online_users_reassigns_missing_leader(self, real_service: ServiceFixture) -> None:
        collaboration_service, repository, socketio = real_service
        users = [{"user_id": "u-2", "username": "B", "avatar": None, "sid": "sid-2", "connected_at": 1}]
        repository.set_leader("wf-1", "sid-old")

        with (
            patch.object(collaboration_service, "_prune_inactive_sessions", return_value=users),
            patch.object(collaboration_service, "_select_graph_leader", return_value="sid-2"),
            patch.object(collaboration_service, "broadcast_leader_change") as broadcast_leader_change,
        ):
            collaboration_service.broadcast_online_users("wf-1")

        assert repository.get_current_leader("wf-1") == "sid-2"
        broadcast_leader_change.assert_called_once_with("wf-1", "sid-2", skip_sid=None)
        socketio.emit.assert_called_once_with(
            "online_users",
            {"workflow_id": "wf-1", "users": users, "leader": "sid-2"},
            room="wf-1",
        )

    def test_refresh_session_state_expires_active_leader(
        self, real_service: ServiceFixture, collaboration_redis: RedisClientWrapper
    ) -> None:
        # Arrange
        collaboration_service, repository, _socketio = real_service
        seed_session(repository, "sid-1")
        repository.set_leader("wf-1", "sid-1")
        collaboration_redis.expire(repository.leader_key("wf-1"), 1)

        with patch.object(collaboration_service, "is_session_active", return_value=True):
            # Act
            collaboration_service.refresh_session_state("wf-1", "sid-1")

        # Assert
        assert repository.server_heartbeat_exists("server-1")
        assert collaboration_redis.ttl(repository.leader_key("wf-1")) == 3600
        assert repository.get_current_leader("wf-1") == "sid-1"

    def test_refresh_session_state_sets_leader_when_missing(self, real_service: ServiceFixture) -> None:
        # Arrange
        collaboration_service, repository, _socketio = real_service
        assert repository.get_current_leader("wf-1") is None
        seed_sessions(
            repository,
            [
                {
                    "user_id": "u-2",
                    "username": "B",
                    "avatar": None,
                    "sid": "sid-2",
                    "connected_at": 1,
                    "graph_active": True,
                }
            ],
        )

        with (
            patch.object(collaboration_service, "is_session_active", return_value=True),
            patch.object(collaboration_service, "broadcast_leader_change") as broadcast_leader_change,
        ):
            # Act
            collaboration_service.refresh_session_state("wf-1", "sid-2")

        # Assert
        assert repository.get_current_leader("wf-1") == "sid-2"
        broadcast_leader_change.assert_called_once_with("wf-1", "sid-2")

    def test_refresh_session_state_replaces_inactive_existing_leader(self, real_service: ServiceFixture) -> None:
        collaboration_service, repository, _socketio = real_service
        repository.set_leader("wf-1", "sid-old")
        seed_session(repository, "sid-new")

        with (
            patch.object(collaboration_service, "is_session_active", return_value=False),
            patch.object(collaboration_service, "broadcast_leader_change") as broadcast_leader_change,
        ):
            collaboration_service.refresh_session_state("wf-1", "sid-new")

        assert repository.get_current_leader("wf-1") == "sid-new"
        broadcast_leader_change.assert_called_once_with("wf-1", "sid-new")

    def test_relay_graph_event_emits_update(self, real_service: ServiceFixture) -> None:
        # Arrange
        collaboration_service, repository, socketio = real_service
        seed_session(repository, "sid-1")
        repository.set_leader("wf-1", "sid-1")

        # Act
        result = collaboration_service.relay_graph_event("sid-1", {"nodes": []})

        # Assert
        assert result == ({"msg": "graph_update_broadcasted"}, 200)
        assert repository.server_heartbeat_exists("server-1")
        socketio.emit.assert_called_once_with("graph_update", {"nodes": []}, room="wf-1", skip_sid="sid-1")

    def test_prune_inactive_sessions_handles_empty_and_removes_stale(self, real_service: ServiceFixture) -> None:
        collaboration_service, repository, _socketio = real_service
        seed_sessions(repository, [])
        assert collaboration_service._prune_inactive_sessions("wf-1") == []

        active = {"sid": "sid-1", "user_id": "u-1", "username": "A", "avatar": None, "connected_at": 1}
        stale = {"sid": "sid-2", "user_id": "u-2", "username": "B", "avatar": None, "connected_at": 2}
        seed_sessions(repository, [active, stale])

        with patch.object(
            collaboration_service,
            "is_session_active",
            side_effect=lambda _workflow_id, sid: sid == "sid-1",
        ):
            users = collaboration_service._prune_inactive_sessions("wf-1")

        assert users == [active]
        assert not repository.session_exists("wf-1", "sid-2")

    def test_is_session_active_guard_branches(
        self, real_service: ServiceFixture, collaboration_redis: RedisClientWrapper
    ) -> None:
        collaboration_service, repository, socketio = real_service
        info = {
            "sid": "sid-1",
            "user_id": "u-1",
            "username": "A",
            "avatar": None,
            "connected_at": 1,
            "server_id": "server-1",
        }
        repository.set_session_info("wf-1", info)
        assert collaboration_service.is_session_active("wf-1", "") is False
        socketio.manager.is_connected.return_value = False
        assert collaboration_service.is_session_active("wf-1", "sid-1") is False
        socketio.manager.is_connected.return_value = True
        assert collaboration_service.is_session_active("wf-1", "sid-1") is True
        socketio.manager.is_connected.side_effect = AttributeError("missing manager")
        assert collaboration_service.is_session_active("wf-1", "sid-1") is False
        socketio.manager.is_connected.side_effect = None

        collaboration_redis.hdel(repository.workflow_key("wf-1"), "sid-1")
        assert collaboration_service.is_session_active("wf-1", "sid-1") is False
        repository.set_session_info("wf-1", info)
        collaboration_redis.delete(repository.sid_key("sid-1"))
        assert collaboration_service.is_session_active("wf-1", "sid-1") is False

    def test_is_session_active_accepts_remote_session_with_live_server(self, real_service: ServiceFixture) -> None:
        collaboration_service, repository, socketio = real_service
        repository.set_session_info(
            "wf-1",
            {
                "sid": "sid-remote",
                "user_id": "u-1",
                "username": "A",
                "avatar": None,
                "connected_at": 1,
                "server_id": "server-2",
            },
        )
        repository.refresh_server_heartbeat("server-2")
        socketio.manager.is_connected.return_value = False
        assert collaboration_service.is_session_active("wf-1", "sid-remote") is True

    def test_is_session_active_rejects_remote_session_with_dead_server(self, real_service: ServiceFixture) -> None:
        collaboration_service, repository, socketio = real_service
        repository.set_session_info(
            "wf-1",
            {
                "sid": "sid-remote",
                "user_id": "u-1",
                "username": "A",
                "avatar": None,
                "connected_at": 1,
                "server_id": "server-2",
            },
        )
        socketio.manager.is_connected.return_value = False
        assert collaboration_service.is_session_active("wf-1", "sid-remote") is False

    @staticmethod
    def _session(sid: str, connected_at: int, graph_active: bool) -> WorkflowSessionInfo:
        return {
            "user_id": f"u-{sid}",
            "username": sid,
            "avatar": None,
            "sid": sid,
            "connected_at": connected_at,
            "graph_active": graph_active,
        }

    def test_select_graph_leader_prefers_visible_preferred(self, real_service: ServiceFixture) -> None:
        collaboration_service, repository, _socketio = real_service
        seed_sessions(
            repository,
            [
                self._session("sid-1", 1, graph_active=True),
                self._session("sid-2", 2, graph_active=True),
            ],
        )

        with patch.object(collaboration_service, "is_session_active", return_value=True):
            result = collaboration_service._select_graph_leader("wf-1", preferred_sid="sid-2")

        assert result == "sid-2"

    def test_select_graph_leader_visible_beats_hidden_preferred(self, real_service: ServiceFixture) -> None:
        collaboration_service, repository, _socketio = real_service
        seed_sessions(
            repository,
            [
                self._session("sid-1", 1, graph_active=False),
                self._session("sid-2", 2, graph_active=True),
            ],
        )

        with patch.object(collaboration_service, "is_session_active", return_value=True):
            result = collaboration_service._select_graph_leader("wf-1", preferred_sid="sid-1")

        assert result == "sid-2"

    def test_select_graph_leader_all_hidden_falls_back_to_preferred(self, real_service: ServiceFixture) -> None:
        collaboration_service, repository, _socketio = real_service
        seed_sessions(
            repository,
            [
                self._session("sid-1", 1, graph_active=False),
                self._session("sid-2", 2, graph_active=False),
            ],
        )

        with patch.object(collaboration_service, "is_session_active", return_value=True):
            result = collaboration_service._select_graph_leader("wf-1", preferred_sid="sid-2")

        assert result == "sid-2"

    def test_select_graph_leader_all_hidden_without_preference_picks_first(self, real_service: ServiceFixture) -> None:
        collaboration_service, repository, _socketio = real_service
        seed_sessions(
            repository,
            [
                self._session("sid-1", 1, graph_active=False),
                self._session("sid-2", 2, graph_active=False),
            ],
        )

        with patch.object(collaboration_service, "is_session_active", return_value=True):
            result = collaboration_service._select_graph_leader("wf-1")

        assert result == "sid-1"

    def test_select_graph_leader_require_graph_active_returns_none_when_all_hidden(
        self, real_service: ServiceFixture
    ) -> None:
        collaboration_service, repository, _socketio = real_service
        seed_sessions(
            repository,
            [
                self._session("sid-1", 1, graph_active=False),
            ],
        )

        with patch.object(collaboration_service, "is_session_active", return_value=True):
            result = collaboration_service._select_graph_leader("wf-1", require_graph_active=True)

        assert result is None

    def test_select_graph_leader_no_sessions_returns_none(self, real_service: ServiceFixture) -> None:
        collaboration_service, repository, _socketio = real_service
        seed_sessions(repository, [])

        with patch.object(collaboration_service, "is_session_active", return_value=True):
            result = collaboration_service._select_graph_leader("wf-1")

        assert result is None

    def test_handle_leader_disconnect_elects_hidden_session_when_no_visible_remains(
        self, real_service: ServiceFixture
    ) -> None:
        collaboration_service, repository, _socketio = real_service
        repository.set_leader("wf-1", "sid-old")
        seed_sessions(
            repository,
            [
                self._session("sid-2", 2, graph_active=False),
            ],
        )

        with (
            patch.object(collaboration_service, "is_session_active", return_value=True),
            patch.object(collaboration_service, "broadcast_leader_change") as broadcast_leader_change,
        ):
            collaboration_service.handle_leader_disconnect("wf-1", "sid-old")

        assert repository.get_current_leader("wf-1") == "sid-2"
        broadcast_leader_change.assert_called_once_with("wf-1", "sid-2", skip_sid=None)
