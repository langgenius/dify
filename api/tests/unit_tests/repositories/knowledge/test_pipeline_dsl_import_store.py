"""Redis records of pipeline DSL imports. Their keys and JSON are read across deployments, so both are pinned."""

from dataclasses import dataclass, field
from unittest.mock import MagicMock

import pytest
from redis import RedisError
from redis.lock import Lock

from core.plugin.entities.plugin import PluginDependency
from extensions.ext_redis import RedisClientWrapper
from repositories.knowledge.rag_pipeline.pipeline_dsl_import_store import RedisPipelineDslImportStore
from services.entities.dsl_import_status import ImportMode
from services.rag_pipeline.dsl.contracts import PendingPipelineImport
from services.rag_pipeline.dsl.errors import PendingImportError, PipelineDslDependencyError

# Both records exactly as the implementation this store replaced wrote them.
PENDING_IMPORT_JSON = (
    '{"tenant_id":"11111111-1111-1111-1111-111111111111","account_id":"acc-1","import_mode":"yaml-content",'
    '"yaml_content":"version: 0.2.0\\n","pipeline_id":null}'
)
DEPENDENCIES_JSON = (
    '{"dependencies":[{"type":"marketplace","value":{"marketplace_plugin_unique_identifier":'
    '"langgenius/openai:0.0.1@abc","version":null},"current_identifier":null}],"pipeline_id":"p-1"}'
)
PENDING_IMPORT = PendingPipelineImport(
    workspace_id="11111111-1111-1111-1111-111111111111",
    account_id="acc-1",
    mode=ImportMode.YAML_CONTENT,
    yaml_content="version: 0.2.0\n",
    target_pipeline_id=None,
)
DEPENDENCY = PluginDependency.model_validate(
    {"type": "marketplace", "value": {"marketplace_plugin_unique_identifier": "langgenius/openai:0.0.1@abc"}}
)


@dataclass
class InMemoryRedis:
    """Keep records in memory and use the Redis test transport for confirmation locks."""

    lock_client: RedisClientWrapper
    values: dict[str, str | bytes] = field(default_factory=dict)
    expiries: dict[str, int] = field(default_factory=dict)
    failing: bool = False

    def lock(self, name: str, *, timeout: int, blocking: bool) -> Lock:
        return self.lock_client.lock(name, timeout=timeout, blocking=blocking)

    def setex(self, name: str, time: int, value: str) -> None:
        if self.failing:
            raise RedisError("connection lost")
        self.values[name] = value
        self.expiries[name] = time

    def get(self, name: str) -> str | bytes | None:
        return self.values.get(name)

    def delete(self, *names: str) -> None:
        if self.failing:
            raise RedisError("connection lost")
        for name in names:
            self.values.pop(name, None)


@pytest.fixture
def redis(redis_transport: tuple[RedisClientWrapper, MagicMock]) -> InMemoryRedis:
    return InMemoryRedis(lock_client=redis_transport[0])


@pytest.fixture
def store(redis: InMemoryRedis) -> RedisPipelineDslImportStore:
    return RedisPipelineDslImportStore(redis=redis)


class TestPendingImports:
    def test_confirmation_can_be_acquired_again_after_release(
        self, store: RedisPipelineDslImportStore, redis_transport: tuple[RedisClientWrapper, MagicMock]
    ) -> None:
        _, commands = redis_transport
        commands.side_effect = [True, None, 1, True]

        release = store.acquire_confirmation("import-1", "account-1")
        assert release is not None
        key = "app_import_info:import-1:confirm:account-1"
        token = commands.call_args.args[2]
        commands.assert_called_with("SET", key, token, "NX", "PX", 600_000)
        assert store.acquire_confirmation("import-1", "account-1") is None
        release()
        assert commands.call_args.args[-2:] == (key, token)
        assert store.acquire_confirmation("import-1", "account-1") is not None

    def test_a_held_import_is_written_in_the_established_format_for_ten_minutes(
        self, store: RedisPipelineDslImportStore, redis: InMemoryRedis
    ) -> None:
        store.hold("import-1", PENDING_IMPORT)

        assert redis.values == {"app_import_info:import-1": PENDING_IMPORT_JSON}
        assert redis.expiries == {"app_import_info:import-1": 600}

    @pytest.mark.parametrize("stored", [PENDING_IMPORT_JSON, PENDING_IMPORT_JSON.encode()], ids=["text", "bytes"])
    def test_an_import_held_before_the_rewrite_is_read(
        self, store: RedisPipelineDslImportStore, redis: InMemoryRedis, stored: str | bytes
    ) -> None:
        redis.values["app_import_info:import-1"] = stored

        assert store.load("import-1") == PENDING_IMPORT

    def test_an_unknown_import_is_none(self, store: RedisPipelineDslImportStore) -> None:
        assert store.load("import-1") is None

    @pytest.mark.parametrize(
        "stored",
        ["not json", '{"tenant_id":"t"}', PENDING_IMPORT_JSON.replace("yaml-content", "unknown-mode")],
        ids=["not-json", "missing-fields", "unknown-mode"],
    )
    def test_an_unreadable_record_is_a_pending_import_error(
        self, store: RedisPipelineDslImportStore, redis: InMemoryRedis, stored: str
    ) -> None:
        redis.values["app_import_info:import-1"] = stored

        with pytest.raises(PendingImportError, match="Invalid import information"):
            store.load("import-1")

    def test_an_unreadable_record_does_not_print_the_held_document(
        self, store: RedisPipelineDslImportStore, redis: InMemoryRedis
    ) -> None:
        redis.values["app_import_info:import-1"] = '{"yaml_content": "api_key: sk-secret"}'

        with pytest.raises(PendingImportError) as error:
            store.load("import-1")

        assert "sk-secret" not in str(error.value.__cause__)

    def test_a_consumed_import_is_gone(self, store: RedisPipelineDslImportStore, redis: InMemoryRedis) -> None:
        store.hold("import-1", PENDING_IMPORT)

        store.consume("import-1")

        assert redis.values == {}

    def test_a_failed_removal_is_raised(self, store: RedisPipelineDslImportStore, redis: InMemoryRedis) -> None:
        store.hold("import-1", PENDING_IMPORT)
        redis.failing = True

        with pytest.raises(PendingImportError, match="Failed to remove the confirmed import information"):
            store.consume("import-1")

        assert "app_import_info:import-1" in redis.values

    def test_a_failed_hold_is_raised(self, store: RedisPipelineDslImportStore, redis: InMemoryRedis) -> None:
        redis.failing = True

        with pytest.raises(RedisError):
            store.hold("import-1", PENDING_IMPORT)


class TestRememberedDependencies:
    def test_dependencies_are_written_in_the_established_format_for_ten_minutes(
        self, store: RedisPipelineDslImportStore, redis: InMemoryRedis
    ) -> None:
        store.remember_dependencies("p-1", [DEPENDENCY])

        assert redis.values == {"app_check_dependencies:p-1": DEPENDENCIES_JSON}
        assert redis.expiries == {"app_check_dependencies:p-1": 600}

    def test_dependencies_remembered_before_the_rewrite_are_read(
        self, store: RedisPipelineDslImportStore, redis: InMemoryRedis
    ) -> None:
        redis.values["app_check_dependencies:p-1"] = DEPENDENCIES_JSON

        assert store.load_dependencies("p-1") == [DEPENDENCY]

    def test_a_pipeline_without_a_record_has_none(self, store: RedisPipelineDslImportStore) -> None:
        assert store.load_dependencies("p-1") == []

    def test_an_unreadable_record_is_a_dependency_error(
        self, store: RedisPipelineDslImportStore, redis: InMemoryRedis
    ) -> None:
        redis.values["app_check_dependencies:p-1"] = "not json"

        with pytest.raises(PipelineDslDependencyError, match="Invalid dependency information"):
            store.load_dependencies("p-1")

    def test_a_failed_write_is_not_raised(self, store: RedisPipelineDslImportStore, redis: InMemoryRedis) -> None:
        redis.failing = True

        store.remember_dependencies("p-1", [DEPENDENCY])

        assert redis.values == {}
