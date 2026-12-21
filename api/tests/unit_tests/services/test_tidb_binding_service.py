import threading
import uuid
from collections.abc import Callable, Generator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Never, Unpack
from unittest.mock import MagicMock, patch

import httpx
import pytest
from dify_vdb_tidb_on_qdrant.tidb_service import TidbService
from redis.exceptions import LockError
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from typing_extensions import TypedDict

from models.account import Tenant
from models.dataset import Dataset, TidbAuthBinding
from models.enums import TidbAuthBindingStatus
from repositories.knowledge.embedding.tidb_binding_repository import SQLAlchemyTidbBindingRepository
from services.knowledge.embedding import tidb as service
from services.knowledge.embedding.contracts import Embeddings
from services.knowledge.embedding.vector import Vector
from tests.helpers.unit.knowledge_fs_core_fakes import RecordingCallable


@dataclass(frozen=True)
class _Redis:
    lock: RecordingCallable


@dataclass(frozen=True)
class _Environment:
    bindings: service.TidbBindingService
    store: SQLAlchemyTidbBindingRepository
    engine: Engine
    tenants: list[Tenant]
    redis: _Redis
    create: MagicMock
    get: MagicMock


class _CredentialFields(TypedDict, total=False, closed=True):
    account: str
    password: str
    qdrant_endpoint: str | None


class _BindingFields(TypedDict, total=False, closed=True):
    account: str
    password: str
    qdrant_endpoint: str | None
    active: bool
    status: TidbAuthBindingStatus


def _unused(_value: object) -> Never:
    raise AssertionError("Unexpected vector dependency")


class _UnusedEmbeddings(Embeddings):
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError

    def embed_multimodal_documents(self, multimodel_documents: list[dict[str, object]]) -> list[list[float]]:
        raise NotImplementedError

    def embed_query(self, text: str) -> list[float]:
        raise NotImplementedError

    def embed_multimodal_query(self, multimodel_document: dict[str, object]) -> list[float]:
        raise NotImplementedError


@pytest.fixture
def environment(
    sqlite_engine: Engine, monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]
) -> Generator[_Environment]:
    store = SQLAlchemyTidbBindingRepository(sessionmaker(sqlite_engine))
    binding_service = service.TidbBindingService(store)
    lock = threading.Lock()

    @contextmanager
    def acquire(*_args: object, **_kwargs: object) -> Generator[None]:
        with lock:
            yield

    redis = _Redis(lock=RecordingCallable(side_effect=acquire))
    monkeypatch.setattr(service, "redis_client", redis)
    config_overrides(
        TIDB_PROJECT_ID="project",
        TIDB_API_URL="https://tidb.test",
        TIDB_PUBLIC_KEY="public",
        TIDB_PRIVATE_KEY="private",
        TIDB_REGION="region",
        TIDB_SPEND_LIMIT=10,
        TIDB_ON_QDRANT_URL=None,
    )
    with Session(sqlite_engine, expire_on_commit=False) as session, session.begin():
        tenants = [Tenant(name="one"), Tenant(name="two")]
        session.add_all(tenants)
    with (
        patch.object(TidbService, "start_tidb_serverless_cluster", return_value="new-cluster") as create,
        patch.object(
            TidbService,
            "get_tidb_serverless_cluster",
            return_value={
                "state": "ACTIVE",
                "userPrefix": "tenant-prefix",
                "endpoints": {"public": {"host": "tenant.tidb.test"}},
            },
        ) as get,
    ):
        yield _Environment(
            bindings=binding_service,
            store=store,
            engine=sqlite_engine,
            tenants=tenants,
            redis=redis,
            create=create,
            get=get,
        )


def add_binding(env: _Environment, *, tenant: str | None = None, **changes: Unpack[_BindingFields]) -> TidbAuthBinding:
    with Session(env.engine, expire_on_commit=False) as session, session.begin():
        binding = TidbAuthBinding(
            tenant_id=tenant,
            cluster_id=uuid.uuid4().hex,
            cluster_name="cluster",
            account=changes.get("account", "account"),
            password=changes.get("password", "password"),
            qdrant_endpoint=changes.get("qdrant_endpoint", "https://qdrant.tenant.test"),
            active=changes.get("active", False),
            status=changes.get("status", TidbAuthBindingStatus.ACTIVE),
        )
        session.add(binding)
    return binding


def bindings(env: _Environment) -> Sequence[TidbAuthBinding]:
    with Session(env.engine) as session:
        return session.scalars(select(TidbAuthBinding)).all()


def test_existing_binding_routes_to_its_tenant_without_allocation(environment: _Environment) -> None:
    env = environment
    other = add_binding(env, tenant=env.tenants[1].id, active=True)
    own = add_binding(env, tenant=env.tenants[0].id, active=True)
    result = environment.bindings.resolve(env.tenants[0].id, allow_create=True)
    assert result.id == own.id != other.id
    env.redis.lock.assert_not_called()
    env.create.assert_not_called()
    env.get.assert_not_called()


def test_read_without_binding_never_allocates(environment: _Environment) -> None:
    with pytest.raises(service.TidbBindingUnavailableError, match="no active"):
        environment.bindings.resolve(environment.tenants[0].id, allow_create=False)
    environment.create.assert_not_called()
    environment.redis.lock.assert_not_called()
    assert bindings(environment) == []


def test_idle_claim_is_persisted_without_cloud_credentials(
    environment: _Environment, config_overrides: Callable[..., None]
) -> None:
    env = environment
    idle = add_binding(env)
    config_overrides(TIDB_PUBLIC_KEY=None, TIDB_PRIVATE_KEY=None)
    result = environment.bindings.resolve(env.tenants[0].id, allow_create=True)
    assert result.id == idle.id
    assert result.active
    assert result.tenant_id == env.tenants[0].id
    assert bindings(env)[0].tenant_id == env.tenants[0].id
    env.create.assert_not_called()
    env.get.assert_not_called()


@pytest.mark.parametrize(
    "invalid",
    [
        {"active": True},
        {"status": TidbAuthBindingStatus.CREATING},
        {"qdrant_endpoint": None},
        {"qdrant_endpoint": ""},
        {"account": ""},
        {"password": ""},
    ],
)
def test_unusable_idle_cluster_is_not_claimed(environment: _Environment, invalid: _BindingFields) -> None:
    env = environment
    unusable = add_binding(env, **invalid)
    usable = add_binding(env)
    result = environment.bindings.resolve(env.tenants[0].id, allow_create=True)
    assert result.id == usable.id != unusable.id
    env.create.assert_not_called()


def test_assigned_inactive_cluster_cannot_be_claimed_by_another_tenant(environment: _Environment) -> None:
    env = environment
    assigned = add_binding(env, tenant=env.tenants[1].id)
    idle = add_binding(env)
    assert environment.bindings.resolve(env.tenants[0].id, allow_create=True).id == idle.id
    assert next(item for item in bindings(env) if item.id == assigned.id).tenant_id == env.tenants[1].id


def test_legacy_global_endpoint_fallback_can_claim_idle_cluster(
    environment: _Environment, config_overrides: Callable[..., None]
) -> None:
    idle = add_binding(environment, qdrant_endpoint=None)
    config_overrides(TIDB_ON_QDRANT_URL="https://legacy.test")
    assert environment.bindings.resolve(environment.tenants[0].id, allow_create=True).id == idle.id


def test_creation_reserves_before_cloud_call_and_resumes_same_cluster(environment: _Environment) -> None:
    env = environment
    tenant_id = env.tenants[0].id

    def create(**kwargs: object) -> str:
        stored = bindings(env)
        assert len(stored) == 1
        assert stored[0].tenant_id == tenant_id
        assert stored[0].cluster_id == ""
        assert stored[0].status == TidbAuthBindingStatus.CREATING
        assert kwargs["password"] == stored[0].password
        assert kwargs["display_name"] == stored[0].cluster_name
        return "created-id"

    env.create.side_effect = create
    with pytest.raises(service.TidbBindingPendingError):
        environment.bindings.resolve(tenant_id, allow_create=True)
    assert bindings(env)[0].cluster_id == "created-id"
    env.get.return_value = {"state": "CREATING"}
    with pytest.raises(service.TidbBindingPendingError):
        environment.bindings.resolve(tenant_id, allow_create=True)
    env.get.return_value = {"state": "ACTIVE", "userPrefix": "prefix", "endpoints": {"public": {"host": "host.test"}}}
    ready = environment.bindings.resolve(tenant_id, allow_create=True)
    assert ready.account == "prefix.root"
    assert ready.qdrant_endpoint == "https://qdrant-host.test"
    assert ready.status == TidbAuthBindingStatus.ACTIVE
    assert len(bindings(env)) == 1
    env.create.assert_called_once()
    assert env.get.call_args.args[-1] == "created-id"


@pytest.mark.parametrize(
    "cluster", [None, [], {"state": "CREATING"}, {"state": "ACTIVE"}, {"state": "ACTIVE", "userPrefix": "p"}]
)
def test_pending_cluster_is_not_marked_ready_until_endpoint_and_account_exist(
    environment: _Environment, cluster: object
) -> None:
    env = environment
    add_binding(env, tenant=env.tenants[0].id, active=True, status=TidbAuthBindingStatus.CREATING)
    env.get.return_value = cluster
    with pytest.raises(service.TidbBindingPendingError):
        environment.bindings.resolve(env.tenants[0].id, allow_create=True)
    assert bindings(env)[0].status == TidbAuthBindingStatus.CREATING
    env.create.assert_not_called()


def test_readiness_network_failure_keeps_cluster_for_retry(environment: _Environment) -> None:
    env = environment
    own = add_binding(env, tenant=env.tenants[0].id, active=True, status=TidbAuthBindingStatus.CREATING)
    env.get.side_effect = RuntimeError("secret provider response")
    with pytest.raises(service.TidbBindingPendingError) as error:
        environment.bindings.resolve(env.tenants[0].id, allow_create=True)
    assert "secret" not in str(error.value)
    assert bindings(env)[0].cluster_id == own.cluster_id
    env.create.assert_not_called()


def test_uncertain_create_is_not_reissued_on_retry(environment: _Environment) -> None:
    env = environment
    env.create.side_effect = TimeoutError("private cloud credentials")
    with pytest.raises(service.TidbBindingUnavailableError, match="reconciliation"):
        environment.bindings.resolve(env.tenants[0].id, allow_create=True)
    with pytest.raises(service.TidbBindingUnavailableError, match="reconciliation"):
        environment.bindings.resolve(env.tenants[0].id, allow_create=True)
    assert bindings(env)[0].status == TidbAuthBindingStatus.FAILED
    assert bindings(env)[0].tenant_id == env.tenants[0].id
    env.create.assert_called_once()


def test_missing_config_does_not_reserve_or_call_cloud(
    environment: _Environment, config_overrides: Callable[..., None]
) -> None:
    config_overrides(TIDB_PRIVATE_KEY=None)
    with pytest.raises(service.TidbBindingUnavailableError, match="not configured"):
        environment.bindings.resolve(environment.tenants[0].id, allow_create=True)
    assert bindings(environment) == []
    environment.create.assert_not_called()


def test_unknown_tenant_cannot_allocate_cluster(environment: _Environment) -> None:
    with pytest.raises(service.TidbBindingUnavailableError, match="does not exist"):
        environment.bindings.resolve(str(uuid.uuid4()), allow_create=True)
    assert bindings(environment) == []
    environment.create.assert_not_called()


def test_lock_contention_is_retryable_and_never_creates_without_lock(environment: _Environment) -> None:
    environment.redis.lock.side_effect = LockError("busy")
    with pytest.raises(service.TidbBindingPendingError):
        environment.bindings.resolve(environment.tenants[0].id, allow_create=True)
    assert bindings(environment) == []
    environment.create.assert_not_called()


def test_binding_created_by_another_request_is_rechecked_under_lock(environment: _Environment) -> None:
    env = environment
    own = add_binding(env, tenant=env.tenants[0].id, active=True)
    with patch.object(environment.store, "get", return_value=None):
        assert environment.bindings.resolve(env.tenants[0].id, allow_create=True).id == own.id
    env.create.assert_not_called()


def test_concurrent_first_writes_create_once(environment: _Environment) -> None:
    env = environment
    started, finish = threading.Event(), threading.Event()

    def create(**_kwargs: object) -> str:
        started.set()
        assert finish.wait(5)
        return "one-cluster"

    def resolve() -> None:
        with pytest.raises(service.TidbBindingPendingError):
            environment.bindings.resolve(env.tenants[0].id, allow_create=True)

    env.create.side_effect = create
    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(resolve)
        try:
            assert started.wait(5)
            executor.submit(resolve).result(timeout=5)
            env.create.assert_called_once()
        finally:
            finish.set()
        first.result(timeout=5)
    assert len(bindings(env)) == 1
    assert bindings(env)[0].cluster_id == "one-cluster"


def test_concurrent_tenants_claim_different_idle_clusters(environment: _Environment) -> None:
    env = environment
    idle = {add_binding(env).id, add_binding(env).id}
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(environment.bindings.resolve, tenant.id, allow_create=True) for tenant in env.tenants
        ]
        results = [future.result(timeout=5) for future in futures]
    assert {result.id for result in results} == idle
    assert {result.tenant_id for result in results} == {tenant.id for tenant in env.tenants}
    env.create.assert_not_called()


def test_binding_revoked_during_readiness_is_not_reactivated(environment: _Environment) -> None:
    env = environment
    own = add_binding(env, tenant=env.tenants[0].id, active=True, status=TidbAuthBindingStatus.CREATING)
    ready = env.get.return_value

    def revoke(*_args: object) -> object:
        with Session(env.engine) as session, session.begin():
            row = session.get(TidbAuthBinding, own.id)
            assert row is not None
            row.active = False
        return ready

    env.get.side_effect = revoke
    with pytest.raises(service.TidbBindingUnavailableError, match="changed"):
        environment.bindings.resolve(env.tenants[0].id, allow_create=True)
    assert not bindings(env)[0].active


@pytest.mark.parametrize("missing", [{"account": ""}, {"password": ""}, {"qdrant_endpoint": None}])
def test_incomplete_active_binding_is_not_silently_replaced(
    environment: _Environment, missing: _CredentialFields
) -> None:
    env = environment
    add_binding(env, tenant=env.tenants[0].id, active=True, **missing)
    with pytest.raises(service.TidbBindingUnavailableError, match="incomplete"):
        environment.bindings.resolve(env.tenants[0].id, allow_create=True)
    env.create.assert_not_called()


def test_cloud_create_reuses_configured_budget_and_has_bounded_timeout(config_overrides: Callable[..., None]) -> None:
    config_overrides(TIDB_SPEND_LIMIT=12)
    response = httpx.Response(200, json={"clusterId": "created"}, request=httpx.Request("POST", "https://cloud.test"))
    with patch("dify_vdb_tidb_on_qdrant.tidb_service._tidb_http_client") as http:
        http.post.return_value = response
        assert (
            TidbService.start_tidb_serverless_cluster(
                "project",
                "https://cloud.test",
                "pub",
                "priv",
                "region",
                display_name="saved-name",
                password="saved-password",
            )
            == "created"
        )
    assert http.post.call_args.kwargs["json"] == {
        "displayName": "saved-name",
        "region": {"name": "region"},
        "labels": {"tidb.cloud/project": "project"},
        "spendingLimit": {"monthly": 12},
        "rootPassword": "saved-password",
    }
    assert http.post.call_args.kwargs["timeout"].read == 30


@pytest.mark.parametrize(
    "response", [httpx.Response(500), httpx.Response(200, json={}), httpx.Response(200, json={"clusterId": 1})]
)
def test_invalid_create_response_never_becomes_a_cluster_binding(response: httpx.Response) -> None:
    response.request = httpx.Request("POST", "https://cloud.test")
    with patch("dify_vdb_tidb_on_qdrant.tidb_service._tidb_http_client") as http:
        http.post.return_value = response
        with pytest.raises((httpx.HTTPStatusError, ValueError)):
            TidbService.start_tidb_serverless_cluster(
                "project", "https://cloud.test", "pub", "priv", "region", display_name="name", password="password"
            )


def test_tidb_vector_factory_uses_shared_binding_and_resumes_pending(environment: _Environment) -> None:
    from dify_vdb_tidb_on_qdrant import tidb_on_qdrant_vector
    from flask import current_app

    from services.knowledge.embedding.vector import VectorRuntime

    binding = add_binding(environment, tenant=environment.tenants[0].id, active=True)
    dataset = Dataset(id=str(uuid.uuid4()), tenant_id=environment.tenants[0].id)
    with (
        patch.dict(
            current_app.extensions,
            knowledge_vectors=VectorRuntime(embedding=_unused, collection_name=_unused, tidb=environment.bindings),
        ),
        patch.object(Vector, "get_vector_factory", return_value=tidb_on_qdrant_vector.TidbOnQdrantVectorFactory),
        patch.object(
            environment.bindings, "resolve", side_effect=[service.TidbBindingPendingError(), binding]
        ) as resolve,
        patch.object(service.time, "sleep") as sleep,
        patch.object(tidb_on_qdrant_vector, "TidbOnQdrantVector") as vector,
    ):
        Vector(dataset, [], vector_type="tidb_on_qdrant", embeddings=_UnusedEmbeddings())
    assert resolve.call_count == 2
    resolve.assert_called_with(binding.tenant_id, allow_create=True)
    sleep.assert_called_once_with(5)
    assert vector.call_args.kwargs["config"].endpoint == binding.qdrant_endpoint
    assert vector.call_args.kwargs["config"].api_key == "account:password"


def test_tidb_vector_factory_bounds_readiness_wait(environment: _Environment) -> None:
    from dify_vdb_tidb_on_qdrant import tidb_on_qdrant_vector
    from flask import current_app

    from services.knowledge.embedding.vector import VectorRuntime

    dataset = Dataset(id=str(uuid.uuid4()), tenant_id=environment.tenants[0].id)
    with (
        patch.dict(
            current_app.extensions,
            knowledge_vectors=VectorRuntime(embedding=_unused, collection_name=_unused, tidb=environment.bindings),
        ),
        patch.object(Vector, "get_vector_factory", return_value=tidb_on_qdrant_vector.TidbOnQdrantVectorFactory),
        patch.object(environment.bindings, "resolve", side_effect=service.TidbBindingPendingError()),
        patch.object(service.time, "monotonic", side_effect=[0, 901]),
        patch.object(service.time, "sleep") as sleep,
    ):
        with pytest.raises(service.TidbBindingPendingError):
            Vector(dataset, [], vector_type="tidb_on_qdrant", embeddings=_UnusedEmbeddings())
    sleep.assert_not_called()


def test_refresh_idle_clusters_preserves_pending_and_skips_claimed(environment: _Environment) -> None:
    store = environment.store
    store.add_idle(
        [
            service.ProvisionedTidbCluster(cluster_id=key, cluster_name=key, account="root", password="secret")
            for key in ("a", "b", "c")
        ]
    )
    assert store.idle_count() == 3
    assert store.pending() == {"a": None, "b": None, "c": None}
    with Session(environment.engine) as session, session.begin():
        row = session.scalars(select(TidbAuthBinding).where(TidbAuthBinding.cluster_id == "c")).one()
        row.active = True
        row.account = "claimed"
    store.update_idle({"a": ("ready.root", "url"), "b": ("pending.root", None), "c": ("stale", "url")})
    rows = {row.cluster_id: row for row in bindings(environment)}
    assert rows["a"].status == TidbAuthBindingStatus.ACTIVE
    assert rows["a"].qdrant_endpoint == "url"
    assert rows["b"].status == TidbAuthBindingStatus.CREATING
    assert rows["c"].account == "claimed"
    assert store.pending() == {"b": None}
