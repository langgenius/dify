import json
from typing import override
from unittest.mock import Mock

import pytest

from extensions.ext_redis import RedisClientWrapper
from repositories.workflow import collaboration_repository as repo_module
from repositories.workflow.collaboration_repository import WorkflowCollaborationRepository


class TestWorkflowCollaborationRepository:
    @pytest.fixture
    def mock_redis(self, monkeypatch: pytest.MonkeyPatch) -> Mock:
        mock_redis = Mock()
        monkeypatch.setattr(repo_module, "redis_client", mock_redis)
        return mock_redis

    def test_get_sid_mapping_returns_mapping(self, mock_redis: Mock) -> None:
        # Arrange
        mock_redis.get.return_value = b'{"workflow_id":"wf-1","user_id":"u-1","server_id":"server-1"}'
        repository = WorkflowCollaborationRepository()

        # Act
        result = repository.get_sid_mapping("sid-1")

        # Assert
        assert result == {"workflow_id": "wf-1", "user_id": "u-1", "server_id": "server-1"}

    def test_list_sessions_filters_invalid_entries(self, mock_redis: Mock) -> None:
        # Arrange
        mock_redis.hgetall.return_value = {
            b"sid-1": b'{"user_id":"u-1","username":"Jane","sid":"sid-1","connected_at":2}',
            b"sid-2": b'{"username":"Missing","sid":"sid-2"}',
            b"sid-3": b"not-json",
        }
        repository = WorkflowCollaborationRepository()

        # Act
        result = repository.list_sessions("wf-1")

        # Assert
        assert result == [
            {
                "user_id": "u-1",
                "username": "Jane",
                "avatar": None,
                "sid": "sid-1",
                "connected_at": 2,
            }
        ]

    def test_list_sessions_preserves_graph_active_false(self, mock_redis: Mock) -> None:
        # Arrange
        mock_redis.hgetall.return_value = {
            b"sid-1": b'{"user_id":"u-1","username":"Jane","sid":"sid-1","connected_at":2,"graph_active":false}',
        }
        repository = WorkflowCollaborationRepository()

        # Act
        result = repository.list_sessions("wf-1")

        # Assert
        assert result[0]["graph_active"] is False

    def test_get_session_info_returns_session_with_optional_fields(self, mock_redis: Mock) -> None:
        # Arrange
        mock_redis.hget.return_value = (
            b'{"user_id":"u-1","username":"Jane","sid":"sid-1","connected_at":2,'
            b'"server_id":"server-1","graph_active":false}'
        )
        repository = WorkflowCollaborationRepository()

        # Act
        result = repository.get_session_info("wf-1", "sid-1")

        # Assert
        assert result == {
            "user_id": "u-1",
            "username": "Jane",
            "avatar": None,
            "sid": "sid-1",
            "connected_at": 2,
            "server_id": "server-1",
            "graph_active": False,
        }
        mock_redis.hget.assert_called_once_with("workflow_online_users:wf-1", "sid-1")

    def test_get_session_info_returns_none_on_missing_or_bad_json(self, mock_redis: Mock) -> None:
        repository = WorkflowCollaborationRepository()

        mock_redis.hget.return_value = None
        assert repository.get_session_info("wf-1", "sid-1") is None

        mock_redis.hget.return_value = b"not-json"
        assert repository.get_session_info("wf-1", "sid-1") is None

        mock_redis.hget.return_value = b'{"username":"missing-required-keys"}'
        assert repository.get_session_info("wf-1", "sid-1") is None

    def test_update_session_graph_active_uses_atomic_lua_with_prefixed_key(
        self, mock_redis: Mock, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Arrange
        mock_redis.eval.return_value = 1
        monkeypatch.setattr(repo_module, "serialize_redis_name", lambda key: f"dify-prefix:{key}")
        repository = WorkflowCollaborationRepository()

        # Act
        result = repository.update_session_graph_active("wf-1", "sid-1", active=False, sequence=7)

        # Assert
        assert result is True
        script, key_count, workflow_key, sid, active, sequence = mock_redis.eval.call_args.args
        assert key_count == 1
        assert workflow_key == "dify-prefix:workflow_online_users:wf-1"
        assert sid == "sid-1"
        assert active == "0"
        assert sequence == 7
        assert "incoming_sequence <= current_sequence" in script
        assert "cjson.encode(session_info)" in script

    def test_update_session_graph_active_returns_false_when_lua_ignores_update(self, mock_redis: Mock) -> None:
        # Arrange
        mock_redis.eval.return_value = 0
        repository = WorkflowCollaborationRepository()

        # Act
        result = repository.update_session_graph_active("wf-1", "sid-1", active=True, sequence=3)

        # Assert
        assert result is False
        assert mock_redis.eval.call_args.args[-2:] == ("1", 3)

    def test_room_state_lock_is_scoped_to_workflow(self, mock_redis: Mock) -> None:
        expected_lock = Mock()
        mock_redis.lock.return_value = expected_lock
        repository = WorkflowCollaborationRepository()

        lock = repository.room_state_lock("wf-1")

        assert lock is expected_lock
        mock_redis.lock.assert_called_once_with(
            "workflow_graph_view_state_lock:wf-1",
            timeout=repo_module.ROOM_STATE_LOCK_TIMEOUT_SECONDS,
        )

    def test_set_session_info_persists_payload(self, mock_redis: Mock) -> None:
        # Arrange
        mock_redis.exists.return_value = True
        repository = WorkflowCollaborationRepository()
        payload = {
            "user_id": "u-1",
            "username": "Jane",
            "avatar": None,
            "sid": "sid-1",
            "connected_at": 1,
            "server_id": "server-1",
        }

        # Act
        repository.set_session_info("wf-1", payload)

        # Assert
        assert mock_redis.hset.called
        workflow_key, sid, session_json = mock_redis.hset.call_args_list[0].args
        assert workflow_key == "workflow_online_users:wf-1"
        assert sid == "sid-1"
        assert json.loads(session_json)["user_id"] == "u-1"
        server_sessions_key, server_sid, server_workflow_id = mock_redis.hset.call_args_list[1].args
        assert server_sessions_key == "ws_server_sessions:server-1"
        assert server_sid == "sid-1"
        assert server_workflow_id == "wf-1"
        assert mock_redis.set.called
        _sid_key, sid_mapping_json = mock_redis.set.call_args.args
        assert json.loads(sid_mapping_json)["server_id"] == "server-1"

    def test_delete_session_removes_server_session_mapping(self, mock_redis: Mock) -> None:
        mock_redis.get.return_value = b'{"workflow_id":"wf-1","user_id":"u-1","server_id":"server-1"}'
        repository = WorkflowCollaborationRepository()

        repository.delete_session("wf-1", "sid-1")

        mock_redis.hdel.assert_any_call("ws_server_sessions:server-1", "sid-1")
        mock_redis.hdel.assert_any_call("workflow_online_users:wf-1", "sid-1")
        mock_redis.delete.assert_called_once_with("ws_sid_map:sid-1")

    def test_refresh_session_state_expires_keys(self, mock_redis: Mock) -> None:
        # Arrange
        mock_redis.exists.return_value = True
        repository = WorkflowCollaborationRepository()

        # Act
        repository.refresh_session_state("wf-1", "sid-1")

        # Assert
        assert mock_redis.expire.call_count == 2

    def test_get_current_leader_decodes_bytes(self, mock_redis: Mock) -> None:
        # Arrange
        mock_redis.get.return_value = b"sid-1"
        repository = WorkflowCollaborationRepository()

        # Act
        result = repository.get_current_leader("wf-1")

        # Assert
        assert result == "sid-1"

    def test_set_leader_if_absent_uses_nx(self, mock_redis: Mock) -> None:
        # Arrange
        mock_redis.set.return_value = True
        repository = WorkflowCollaborationRepository()

        # Act
        result = repository.set_leader_if_absent("wf-1", "sid-1")

        # Assert
        assert result is True
        _key, _value = mock_redis.set.call_args.args
        assert _key == "workflow_leader:wf-1"
        assert _value == "sid-1"
        assert mock_redis.set.call_args.kwargs["nx"] is True
        assert "ex" in mock_redis.set.call_args.kwargs

    def test_get_session_sids_decodes(self, mock_redis: Mock) -> None:
        # Arrange
        mock_redis.hkeys.return_value = [b"sid-1", "sid-2"]
        repository = WorkflowCollaborationRepository()

        # Act
        result = repository.get_session_sids("wf-1")

        # Assert
        assert result == ["sid-1", "sid-2"]

    def test_refresh_server_heartbeat_sets_ttl(self, mock_redis: Mock) -> None:
        repository = WorkflowCollaborationRepository()

        repository.refresh_server_heartbeat("server-1")

        mock_redis.set.assert_called_once()
        key, value = mock_redis.set.call_args.args
        assert key == "ws_server_heartbeat:server-1"
        assert value == "1"
        assert mock_redis.set.call_args.kwargs["ex"] > 0

    def test_server_heartbeat_exists(self, mock_redis: Mock) -> None:
        mock_redis.exists.return_value = 1
        repository = WorkflowCollaborationRepository()

        assert repository.server_heartbeat_exists("server-1") is True
        mock_redis.exists.assert_called_once_with("ws_server_heartbeat:server-1")

    def test_refresh_server_sessions_refreshes_owned_session_ttls(self, mock_redis: Mock) -> None:
        mock_redis.hgetall.return_value = {b"sid-1": b"wf-1"}
        mock_redis.get.side_effect = [
            b'{"workflow_id":"wf-1","user_id":"u-1","server_id":"server-1","page_id":"page-1"}',
            b'{"sid":"sid-1","sequence":1}',
        ]
        mock_redis.exists.return_value = 1
        repository = WorkflowCollaborationRepository()

        repository.refresh_server_sessions("server-1")

        mock_redis.expire.assert_any_call("workflow_online_users:wf-1", 3600)
        mock_redis.expire.assert_any_call("ws_sid_map:sid-1", 3600)
        mock_redis.expire.assert_any_call("workflow_page_session:wf-1:u-1:page-1", 3600)
        mock_redis.expire.assert_any_call("ws_server_sessions:server-1", 3600)

    def test_refresh_server_sessions_drops_stale_sid(self, mock_redis: Mock) -> None:
        mock_redis.hgetall.return_value = {b"sid-stale": b"wf-1"}
        mock_redis.get.return_value = None
        repository = WorkflowCollaborationRepository()

        repository.refresh_server_sessions("server-1")

        mock_redis.hdel.assert_called_once_with("ws_server_sessions:server-1", "sid-stale")


def test_online_users_batches_existing_hashes_and_ignores_corrupt_values() -> None:
    pipelines = []

    class Pipeline:
        def __init__(self) -> None:
            self.keys = []

        def hgetall(self, key: str) -> None:
            self.keys.append(key)

        def execute(self) -> list[dict[bytes, bytes]]:
            return [
                {b"good": b'{"user_id":"u","username":"User"}', b"corrupt": b"bad", b"array": b"[]"} for _ in self.keys
            ]

    class Redis(RedisClientWrapper):
        @override
        def pipeline(self, transaction: bool = True, shard_hint: str | None = None) -> Pipeline:
            assert transaction is False
            assert shard_hint is None
            pipe = Pipeline()
            pipelines.append(pipe)
            return pipe

    repository = WorkflowCollaborationRepository(redis=Redis())
    app_ids = [str(index) for index in range(51)]
    result = repository.online_users(app_ids)
    assert [len(pipe.keys) for pipe in pipelines] == [50, 1]
    assert pipelines[0].keys[0] == "workflow_online_users:0"
    assert list(result) == app_ids
    assert result["50"] == [{"user_id": "u", "username": "User"}]
