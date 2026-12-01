import json
from collections.abc import Callable, Generator, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from functools import partial
from threading import Event
from typing import override
from unittest.mock import MagicMock

import gevent
import httpx
import pytest
from gevent.socket import socketpair
from redis import Connection, ConnectionPool, Redis
from redis.driver_info import DriverInfo

from core.helper import ssrf_proxy as ssrf_module
from extensions.application_services.moderation import build_llm_moderation_guard
from extensions.ext_redis import RedisClientWrapper
from libs.helper import RateLimiter
from machinery.context import AppRequestContext
from services.hosted_moderation_adapters import (
    HostedModerationAdmissionPool,
    OpenAIHostedModerationClient,
    RedisHostedModerationVerdictCache,
    acquire_gevent_moderation_slot,
)
from services.hosted_moderation_service import BatchedHostedModerationService, HostedModerationUnavailableError
from services.moderation_invocation_errors import PlatformModerationRejectedInvocationError
from services.moderation_service import ModerationRule
from tests.helpers.unit.core.model_moderation_fixtures import make_moderated_model


@pytest.fixture
def openai_transport(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[list[httpx.Request], list[httpx.Response]]]:
    requests: list[httpx.Request] = []
    responses: list[httpx.Response] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return responses.pop(0)

    with httpx.Client(transport=httpx.MockTransport(handle), follow_redirects=True) as transport:

        def get_client(verify: bool) -> httpx.Client:
            assert verify
            return transport

        monkeypatch.setattr(ssrf_module, "_get_ssrf_client", get_client)
        yield requests, responses


@pytest.fixture(params=["gevent", "blocking"])
def rpm_admission(
    request: pytest.FixtureRequest,
    redis_transport: tuple[RedisClientWrapper, MagicMock],
) -> Iterator[tuple[Callable[[], None], MagicMock]]:
    redis, commands = redis_transport
    commands.return_value = 0
    limiter = RateLimiter("hosted_moderation:rpm:v1", 5000, 60, redis_client=redis)
    if request.param == "gevent":
        yield partial(acquire_gevent_moderation_slot, limiter, timeout_ms=100), commands
    else:
        with ThreadPoolExecutor(max_workers=1) as executor:
            pool = HostedModerationAdmissionPool(executor, capacity=1)
            yield partial(pool.acquire, limiter, timeout_ms=100), commands


def _client(
    *, api_key: str = "platform-key", base_url: str | None = None, acquire_request: Callable[[], None] = lambda: None
) -> OpenAIHostedModerationClient:
    return OpenAIHostedModerationClient(
        http_client=ssrf_module.ssrf_proxy,
        acquire_request=acquire_request,
        api_key=api_key,
        base_url=base_url,
        organization="platform-org",
    )


@pytest.mark.parametrize("base_url", ["https://moderation.example/", "https://moderation.example/v1/"])
def test_openai_sends_one_array_request_with_ordered_verdicts(
    openai_transport: tuple[list[httpx.Request], list[httpx.Response]], base_url: str
) -> None:
    requests, responses = openai_transport
    responses.append(httpx.Response(200, json={"results": [{"flagged": False}, {"flagged": True}]}))
    assert _client(base_url=base_url).moderate(["first", "second"]) == (False, True)
    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == "https://moderation.example/v1/moderations"
    assert request.headers["Authorization"] == "Bearer platform-key"
    assert request.headers["OpenAI-Organization"] == "platform-org"
    assert request.headers["Accept-Encoding"] == "identity"
    assert json.loads(request.content) == {"model": "omni-moderation-latest", "input": ["first", "second"]}


@pytest.mark.parametrize(
    ("results", "error"),
    [
        ([{"flagged": False}], "wrong number"),
        ([{"flagged": False}, {"flagged": "false"}], "malformed response"),
        ([{"flagged": False}, {"original_text": "private"}], "malformed response"),
    ],
)
def test_openai_refuses_incomplete_or_coerced_verdicts(
    openai_transport: tuple[list[httpx.Request], list[httpx.Response]],
    results: list[dict[str, object]],
    error: str,
) -> None:
    _, responses = openai_transport
    responses.append(httpx.Response(200, json={"results": results}))
    with pytest.raises(HostedModerationUnavailableError, match=error) as caught:
        _client().moderate(["first", "second"])
    assert "private" not in str(caught.value)


def test_openai_never_follows_redirects_with_the_platform_key(
    openai_transport: tuple[list[httpx.Request], list[httpx.Response]],
) -> None:
    requests, responses = openai_transport
    responses.append(httpx.Response(307, headers={"Location": "https://redirect.example/moderations"}))
    with pytest.raises(HostedModerationUnavailableError, match="HTTP 307"):
        _client().moderate(["text"])
    assert [request.url.host for request in requests] == ["api.openai.com"]


@pytest.mark.parametrize("base_url", ["http://example.com/v1", "https://user:secret@example.com/v1"])
def test_openai_refuses_insecure_base_urls_before_sending_credentials(
    openai_transport: tuple[list[httpx.Request], list[httpx.Response]], base_url: str
) -> None:
    requests, _ = openai_transport
    with pytest.raises(HostedModerationUnavailableError, match="HTTPS base URL"):
        _client(base_url=base_url).moderate(["text"])
    assert not requests


class _Pipeline:
    def __init__(self, entries: dict[str, tuple[bytes, int]]) -> None:
        self._entries = entries
        self._commands: list[Callable[[], object]] = []

    def _read(self, key: str) -> bytes | None:
        entry = self._entries.get(key)
        return entry[0] if entry else None

    def get(self, key: str) -> None:
        self._commands.append(lambda: self._read(key))

    def set(self, key: str, value: bytes, *, ex: int) -> None:
        self._commands.append(lambda: self._entries.__setitem__(key, (value, ex)))

    def execute(self) -> list[object]:
        return [command() for command in self._commands]


class _Redis(RedisClientWrapper):
    """Capture physical keys and expiry at the Redis command boundary."""

    def __init__(self) -> None:
        super().__init__()
        self.entries: dict[str, tuple[bytes, int]] = {}

    @override
    @contextmanager
    def pipeline(self, transaction: bool = True, shard_hint: str | None = None) -> Generator[_Pipeline]:
        assert not transaction
        assert shard_hint is None
        yield _Pipeline(self.entries)


def test_redis_stores_only_scoped_digests_and_booleans_with_ttl(config_overrides: Callable[..., None]) -> None:
    config_overrides(REDIS_KEY_PREFIX="deployment-1")
    redis = _Redis()
    cache = RedisHostedModerationVerdictCache(redis, ttl=600, hash_key=_client().cache_key)
    verdicts = {"private allow": False, "private flag": True}
    cache.store("tenant-1", verdicts)
    assert cache.lookup("tenant-1", tuple(verdicts)) == verdicts
    assert cache.lookup("tenant-2", tuple(verdicts)) == {}
    assert sorted(redis.entries.values()) == [(b"0", 600), (b"1", 600)]
    assert all(key.startswith("deployment-1:hosted_moderation:v1:") for key in redis.entries)
    assert not any("private" in key or "platform-key" in key for key in redis.entries)

    for changed in [_client(api_key="new-key"), _client(base_url="https://new.example/v1")]:
        rotated = RedisHostedModerationVerdictCache(redis, ttl=600, hash_key=changed.cache_key)
        assert rotated.lookup("tenant-1", tuple(verdicts)) == {}

    key = next(key for key, (value, _) in redis.entries.items() if value == b"1")
    redis.entries[key] = (b"unexpected", 600)
    assert cache.lookup("tenant-1", tuple(verdicts)) == {"private allow": False}


def test_a_rebuilt_service_reuses_redis_verdicts_and_only_sends_new_segments(
    openai_transport: tuple[list[httpx.Request], list[httpx.Response]],
) -> None:
    requests, responses = openai_transport
    redis = _Redis()
    context = AppRequestContext(tenant_id="tenant-1", app_id="app-1")
    rule = ModerationRule(type="openai_moderation", config={"inputs_config": {"enabled": True}})

    def service() -> BatchedHostedModerationService:
        client = _client()
        return BatchedHostedModerationService(
            client=client,
            cache=RedisHostedModerationVerdictCache(redis, ttl=600, hash_key=client.cache_key),
            batch_max_items=32,
            batch_max_text_bytes=8192,
        )

    responses.extend(
        [
            httpx.Response(200, json={"results": [{"flagged": False}, {"flagged": False}]}),
            httpx.Response(200, json={"results": [{"flagged": False}]}),
        ]
    )
    service().check_segments(context, rule=rule, segments=["system", "prior"], phase="input")
    service().check_segments(context, rule=rule, segments=["system", "prior", "new"], phase="input")
    assert [json.loads(request.content)["input"] for request in requests] == [["system", "prior"], ["new"]]
    assert len(redis.entries) == 3


@pytest.mark.parametrize("buffer_size", [4, 5])
@pytest.mark.parametrize("quota_exhausted", [False, True], ids=["upstream-error", "rpm-exhausted"])
def test_stream_uses_cache_only_after_outage_and_retries_on_the_next_invocation(
    openai_transport: tuple[list[httpx.Request], list[httpx.Response]],
    config_overrides: Callable[..., None],
    rpm_admission: tuple[Callable[[], None], MagicMock],
    buffer_size: int,
    quota_exhausted: bool,
) -> None:
    config_overrides(MODERATION_BUFFER_SIZE=buffer_size)
    requests, responses = openai_transport
    acquire, quota = rpm_admission
    context = AppRequestContext(tenant_id="test-tenant-id", app_id="app-1")
    client = _client(acquire_request=acquire)
    cache = RedisHostedModerationVerdictCache(_Redis(), ttl=600, hash_key=client.cache_key)
    cache.store(context.tenant_id, {"flag": True})
    service = BatchedHostedModerationService(client=client, cache=cache, batch_max_items=32, batch_max_text_bytes=8192)
    guard = build_llm_moderation_guard(
        context,
        service=service,
        rule=ModerationRule(
            type="openai_moderation",
            config={"inputs_config": {"enabled": False}, "outputs_config": {"enabled": True}},
        ),
        platform=True,
    )
    instance, provider = make_moderated_model(quota=False, parts=["first", "second", "flag"], moderation=guard)
    if quota_exhausted:
        quota.return_value = 60_000
    else:
        responses.append(httpx.Response(503))
    stream = instance.invoke_llm([], stream=True)
    assert next(stream).delta.message.content == "first"
    assert next(stream).delta.message.content == "second"
    with pytest.raises(PlatformModerationRejectedInvocationError) as rejected:
        next(stream)
    assert rejected.value.phase == "output"
    assert provider.stream_closed
    initial_posts = [] if quota_exhausted else [["first"]]
    assert [json.loads(request.content)["input"] for request in requests] == initial_posts
    assert quota.call_count == 1
    assert cache.lookup(context.tenant_id, ["first", "second", "flag"]) == {"flag": True}

    provider.parts = ["first"]
    quota.return_value = 0
    responses.append(httpx.Response(200, json={"results": [{"flagged": False}]}))
    assert [chunk.delta.message.content for chunk in instance.invoke_llm([], stream=True)] == ["first"]
    assert [json.loads(request.content)["input"] for request in requests] == [*initial_posts, ["first"]]
    assert quota.call_count == 2
    assert cache.lookup(context.tenant_id, ["first"]) == {"first": False}


def test_rpm_denial_is_not_cached_and_nearby_slot_is_retried_once_available(
    openai_transport: tuple[list[httpx.Request], list[httpx.Response]],
    rpm_admission: tuple[Callable[[], None], MagicMock],
) -> None:
    requests, responses = openai_transport
    acquire, commands = rpm_admission
    commands.side_effect = [60_000, 1, 0]
    context = AppRequestContext(tenant_id="tenant", app_id="app")
    rule = ModerationRule(type="openai_moderation", config={"inputs_config": {"enabled": True}})
    client = _client(acquire_request=acquire)
    cache = RedisHostedModerationVerdictCache(_Redis(), ttl=600, hash_key=client.cache_key)
    service = BatchedHostedModerationService(client=client, cache=cache, batch_max_items=32, batch_max_text_bytes=8192)
    with pytest.raises(HostedModerationUnavailableError, match="RPM admission timed out"):
        service.check_segments(context, rule=rule, segments=["one", "two"], phase="input")
    assert not requests
    assert not cache.lookup("tenant", ["one", "two"])

    responses.append(httpx.Response(200, json={"results": [{"flagged": False}, {"flagged": False}]}))
    for _ in range(2):
        service.check_segments(context, rule=rule, segments=["one", "two"], phase="input")
    assert commands.call_count == 3
    assert len(requests) == 1


@pytest.mark.parametrize(("elapsed_ms", "reply_ms"), [(80, 40), (101, 0)], ids=["retry-too-late", "grant-too-late"])
def test_redis_latency_spends_the_original_rpm_budget(
    monkeypatch: pytest.MonkeyPatch,
    openai_transport: tuple[list[httpx.Request], list[httpx.Response]],
    rpm_admission: tuple[Callable[[], None], MagicMock],
    elapsed_ms: int,
    reply_ms: int,
) -> None:
    requests, _ = openai_transport
    acquire, commands = rpm_admission
    now = 0.0
    monkeypatch.setattr("services.hosted_moderation_adapters.monotonic", lambda: now)

    def redis_reply(*_args: object) -> int:
        nonlocal now
        now += elapsed_ms / 1000
        return reply_ms

    commands.side_effect = redis_reply
    with pytest.raises(HostedModerationUnavailableError, match="RPM admission timed out"):
        _client(acquire_request=acquire).moderate(["batch"])
    commands.assert_called_once()
    assert not requests


@pytest.mark.parametrize("caller_expires_first", [False, True], ids=["admission-timeout", "caller-timeout"])
def test_greenlet_admission_interrupts_the_redis_read_and_discards_its_socket(
    monkeypatch: pytest.MonkeyPatch,
    openai_transport: tuple[list[httpx.Request], list[httpx.Response]],
    caller_expires_first: bool,
) -> None:
    requests, _ = openai_transport
    local, peer = socketpair()
    with local, peer, ExitStack() as stack:
        # Use the real Redis command/response path; the peer deliberately never answers EVAL.
        monkeypatch.setattr(Connection, "_connect", lambda _self: local)
        pool = ConnectionPool(protocol=2, max_connections=1, driver_info=DriverInfo(name="", lib_version=""))
        stack.callback(pool.disconnect)
        redis = RedisClientWrapper()
        redis.initialize(stack.enter_context(Redis(connection_pool=pool)))
        limiter = RateLimiter("hosted_moderation:rpm:v1", 5000, 60, redis_client=redis)
        client = _client(
            acquire_request=partial(
                acquire_gevent_moderation_slot, limiter, timeout_ms=500 if caller_expires_first else 50
            )
        )
        expected = gevent.Timeout if caller_expires_first else HostedModerationUnavailableError
        with pytest.raises(expected) as caught, gevent.Timeout(0.05 if caller_expires_first else 2) as parent_timer:
            client.moderate(["batch"])
        if caller_expires_first:
            assert caught.value is parent_timer
        else:
            assert "RPM admission timed out" in str(caught.value)
        assert not requests
        peer.settimeout(1)
        with peer.makefile("rb") as received:
            # EOF before pool teardown proves a late reply cannot reach the next borrower.
            assert b"$4\r\nEVAL\r\n" in received.read()


def test_blocking_redis_times_out_without_a_late_post_or_unbounded_admission_queue(
    openai_transport: tuple[list[httpx.Request], list[httpx.Response]],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
) -> None:
    requests, _ = openai_transport
    redis, commands = redis_transport
    entered, release = Event(), Event()

    def late_permit(*_args: object) -> int:
        entered.set()
        assert release.wait(5)
        return 0

    commands.side_effect = late_permit
    limiter = RateLimiter("hosted_moderation:rpm:v1", 5000, 60, redis_client=redis)
    with ThreadPoolExecutor(max_workers=1) as io, ThreadPoolExecutor(max_workers=1) as caller:
        pool = HostedModerationAdmissionPool(io, capacity=1)
        client = _client(acquire_request=partial(pool.acquire, limiter, timeout_ms=100))
        try:
            first = caller.submit(client.moderate, ["first"])
            assert entered.wait(2)
            with pytest.raises(HostedModerationUnavailableError, match="RPM admission timed out"):
                first.result(timeout=2)
            with pytest.raises(HostedModerationUnavailableError, match="RPM admission timed out"):
                client.moderate(["second"])
        finally:
            release.set()
    assert commands.call_count == 1
    assert not requests


def test_redis_failure_is_a_miss_and_cache_writes_are_best_effort() -> None:
    cache = RedisHostedModerationVerdictCache(RedisClientWrapper(), ttl=600, hash_key=_client().cache_key)
    assert cache.lookup("tenant-1", ["one"]) == {}
    cache.store("tenant-1", {"one": False})
    assert cache.lookup("tenant-1", ["one"]) == {}
