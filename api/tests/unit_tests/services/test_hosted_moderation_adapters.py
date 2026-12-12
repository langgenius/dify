import json
from collections.abc import Callable, Generator, Iterator
from contextlib import ExitStack, contextmanager
from functools import partial
from typing import override
from unittest.mock import MagicMock
from urllib.parse import quote, urlencode

import gevent
import httpcore
import httpx
import pytest
from gevent.monkey import get_original
from gevent.socket import socketpair
from gevent.threadpool import ThreadPool
from redis import Connection, ConnectionPool, Redis
from redis.driver_info import DriverInfo

from core.helper import ssrf_proxy as ssrf_module
from extensions.application_services.moderation import build_llm_moderation_guard, build_platform_moderation_service
from extensions.ext_redis import RedisClientWrapper
from graphon.model_runtime.entities.message_entities import UserPromptMessage
from libs.helper import RateLimiter
from machinery.context import AppRequestContext
from services.hosted_moderation_adapters import OpenAIHostedModerationClient, RedisHostedModerationVerdictCache
from services.hosted_moderation_service import (
    BatchedHostedModerationService,
    HostedModerationCheckTimeoutError,
    HostedModerationDeadline,
    HostedModerationUnavailableError,
)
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


@pytest.fixture
def rpm_quota(redis_transport: tuple[RedisClientWrapper, MagicMock]) -> tuple[Callable[[], int], MagicMock]:
    redis, commands = redis_transport
    commands.return_value = 0
    limiter = RateLimiter("hosted_moderation:rpm:v1", 5000, 60, redis_client=redis)
    return partial(limiter.acquire_ms, "global"), commands


def _client(
    *, api_key: str = "platform-key", base_url: str | None = None, acquire_slot_ms: Callable[[], int] = lambda: 0
) -> OpenAIHostedModerationClient:
    return OpenAIHostedModerationClient(
        http_client=ssrf_module.ssrf_proxy,
        request_timeout_ms=15_000,
        acquire_slot_ms=acquire_slot_ms,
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
    assert _client(base_url=base_url).moderate(
        ["first", "second"], deadline=HostedModerationDeadline.after_ms(15_000)
    ) == (False, True)
    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == "https://moderation.example/v1/moderations"
    assert request.headers["Authorization"] == "Bearer platform-key"
    assert request.headers["OpenAI-Organization"] == "platform-org"
    assert request.headers["Accept-Encoding"] == "identity"
    assert json.loads(request.content) == {"model": "omni-moderation-latest", "input": ["first", "second"]}


@pytest.mark.parametrize(
    ("order", "encoding_layers"),
    [
        pytest.param(("note", "signature"), 1, id="legacy-note-first"),
        pytest.param(("signature", "note"), 1, id="legacy-signature-first"),
        pytest.param(("note", "signature"), 2, id="legacy-double-encoded"),
        pytest.param(("note", "signature"), 0, id="standard-url"),
    ],
)
def test_hosted_moderation_preserves_url_prose_without_sending_signature(
    openai_transport: tuple[list[httpx.Request], list[httpx.Response]],
    order: tuple[str, str],
    encoding_layers: int,
) -> None:
    requests, responses = openai_transport
    responses.append(httpx.Response(200, json={"results": [{"flagged": False}]}))
    note = "Library opens & closes"
    values = {"note": note, "signature": "INERT_TEST_MARKER"}
    query = urlencode([(key, values[key]) for key in order], quote_via=quote)
    tail = "/catalog?" + query
    for _ in range(encoding_layers):
        tail = quote(tail, safe="")
    model_input = json.dumps({"caption": "Catalog.", "source": "https://example.test" + tail})
    guard = build_llm_moderation_guard(
        AppRequestContext(tenant_id="test-tenant-id", app_id=""),
        service=BatchedHostedModerationService(
            client=_client(),
            cache=None,
            check_timeout_ms=15_000,
            batch_max_items=32,
            batch_max_text_bytes=8192,
        ),
        rule=ModerationRule(
            type="openai_moderation", config={"inputs_config": {"enabled": True}, "outputs_config": {"enabled": False}}
        ),
        platform=True,
    )
    instance, provider = make_moderated_model(quota=False, parts=["safe"], moderation=guard)

    instance.invoke_llm([UserPromptMessage(content=model_input)], stream=False)

    (request,) = requests
    assert json.loads(request.content)["input"] == [f"Catalog.\n{note}"]
    assert provider.last_prompt_messages is not None
    assert [message.content for message in provider.last_prompt_messages] == [model_input]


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
        _client().moderate(["first", "second"], deadline=HostedModerationDeadline.after_ms(15_000))
    assert "private" not in str(caught.value)


def test_openai_never_follows_redirects_with_the_platform_key(
    openai_transport: tuple[list[httpx.Request], list[httpx.Response]],
) -> None:
    requests, responses = openai_transport
    responses.append(httpx.Response(307, headers={"Location": "https://redirect.example/moderations"}))
    with pytest.raises(HostedModerationUnavailableError, match="HTTP 307"):
        _client().moderate(["text"], deadline=HostedModerationDeadline.after_ms(15_000))
    assert [request.url.host for request in requests] == ["api.openai.com"]


@pytest.mark.parametrize("base_url", ["http://example.com/v1", "https://user:secret@example.com/v1"])
def test_openai_refuses_insecure_base_urls_before_sending_credentials(
    openai_transport: tuple[list[httpx.Request], list[httpx.Response]], base_url: str
) -> None:
    requests, _ = openai_transport
    with pytest.raises(HostedModerationUnavailableError, match="HTTPS base URL"):
        _client(base_url=base_url).moderate(["text"], deadline=HostedModerationDeadline.after_ms(15_000))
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
    caplog: pytest.LogCaptureFixture,
    openai_transport: tuple[list[httpx.Request], list[httpx.Response]],
    rpm_quota: tuple[Callable[[], int], MagicMock],
) -> None:
    requests, responses = openai_transport
    acquire, commands = rpm_quota
    redis = _Redis()
    context = AppRequestContext(tenant_id="tenant-1", app_id="app-1")
    rule = ModerationRule(type="openai_moderation", config={"inputs_config": {"enabled": True}})

    def service() -> BatchedHostedModerationService:
        client = _client(acquire_slot_ms=acquire)
        return BatchedHostedModerationService(
            client=client,
            cache=RedisHostedModerationVerdictCache(redis, ttl=600, hash_key=client.cache_key),
            check_timeout_ms=15_000,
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
    with caplog.at_level("INFO", logger="services.hosted_moderation_service"):
        service().check_segments(context, rule=rule, segments=["prior", "new"], phase="input")
    assert "batch_count=0 elapsed_s=" in caplog.messages[-1]
    assert [json.loads(request.content)["input"] for request in requests] == [["system", "prior"], ["new"]]
    assert commands.call_count == 2
    assert len(redis.entries) == 3


@pytest.mark.parametrize(
    ("buffer_size", "quota_exhausted"), [(4, False), (5, True)], ids=["upstream-error", "rpm-exhausted"]
)
def test_stream_uses_cache_only_after_outage_and_retries_on_the_next_invocation(
    openai_transport: tuple[list[httpx.Request], list[httpx.Response]],
    config_overrides: Callable[..., None],
    rpm_quota: tuple[Callable[[], int], MagicMock],
    buffer_size: int,
    quota_exhausted: bool,
) -> None:
    config_overrides(MODERATION_BUFFER_SIZE=buffer_size)
    requests, responses = openai_transport
    acquire, quota = rpm_quota
    context = AppRequestContext(tenant_id="test-tenant-id", app_id="app-1")
    client = _client(acquire_slot_ms=acquire)
    cache = RedisHostedModerationVerdictCache(_Redis(), ttl=600, hash_key=client.cache_key)
    cache.store(context.tenant_id, {"flag": True})
    service = BatchedHostedModerationService(
        client=client, cache=cache, check_timeout_ms=15_000, batch_max_items=32, batch_max_text_bytes=8192
    )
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
    initial_posts: list[list[str]] = [] if quota_exhausted else [["first"]]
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


@pytest.mark.parametrize(
    ("elapsed_ms", "reply_ms", "reason"),
    [(80, 40, "RPM slot unavailable before the check deadline"), (101, 0, "check timed out")],
    ids=["retry-too-late", "grant-too-late"],
)
def test_redis_latency_spends_the_shared_check_budget(
    monkeypatch: pytest.MonkeyPatch,
    openai_transport: tuple[list[httpx.Request], list[httpx.Response]],
    rpm_quota: tuple[Callable[[], int], MagicMock],
    elapsed_ms: int,
    reply_ms: int,
    reason: str,
) -> None:
    requests, _ = openai_transport
    acquire, commands = rpm_quota
    now = 0.0
    monkeypatch.setattr("services.hosted_moderation_service.monotonic", lambda: now)

    def redis_reply(*_args: object) -> int:
        nonlocal now
        now += elapsed_ms / 1000
        return reply_ms

    commands.side_effect = redis_reply
    with pytest.raises(HostedModerationUnavailableError, match=reason):
        _client(acquire_slot_ms=acquire).moderate(["batch"], deadline=HostedModerationDeadline.after_ms(100))
    commands.assert_called_once()
    assert not requests


@pytest.mark.parametrize("caller_expires_first", [False, True], ids=["check-timeout", "caller-timeout"])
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
        monkeypatch.setattr("services.hosted_moderation_adapters.is_module_patched", lambda name: name == "socket")
        pool = ConnectionPool(protocol=2, max_connections=1, driver_info=DriverInfo(name="", lib_version=""))
        stack.callback(pool.disconnect)
        redis = RedisClientWrapper()
        redis.initialize(stack.enter_context(Redis(connection_pool=pool)))
        limiter = RateLimiter("hosted_moderation:rpm:v1", 5000, 60, redis_client=redis)
        client = _client(acquire_slot_ms=partial(limiter.acquire_ms, "global"))
        deadline = HostedModerationDeadline.after_ms(500 if caller_expires_first else 50)
        expected = gevent.Timeout if caller_expires_first else HostedModerationCheckTimeoutError
        with pytest.raises(expected) as caught, gevent.Timeout(0.05 if caller_expires_first else 2) as parent_timer:
            client.moderate(["batch"], deadline=deadline)
        if caller_expires_first:
            assert caught.value is parent_timer
        assert not requests
        peer.settimeout(1)
        with peer.makefile("rb") as received:
            # EOF before pool teardown proves a late reply cannot reach the next borrower.
            assert b"$4\r\nEVAL\r\n" in received.read()


@pytest.mark.parametrize("unrelated_work", [False, True], ids=["redis-in-flight", "other-hub-work"])
def test_blocking_quota_query_cannot_send_after_deadline_or_parent_cancellation(
    monkeypatch: pytest.MonkeyPatch,
    openai_transport: tuple[list[httpx.Request], list[httpx.Response]],
    rpm_quota: tuple[Callable[[], int], MagicMock],
    unrelated_work: bool,
) -> None:
    requests, _ = openai_transport
    acquire, commands = rpm_quota
    # Stall a native worker even when the test caller itself runs with gevent patching.
    gate = get_original("_thread", "allocate_lock")()

    def blocked_work(*_args: object) -> int:
        assert gate.acquire(timeout=3)
        gate.release()
        return 0

    commands.side_effect = blocked_work
    client = _client(acquire_slot_ms=acquire)
    pool = ThreadPool(1)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(gevent.get_hub(), "threadpool", pool)
            patch.setattr("services.hosted_moderation_adapters.is_module_patched", lambda _name: False)
            with gevent.Timeout(2), gate:
                if unrelated_work:
                    pool.spawn(blocked_work)
                    with pytest.raises(gevent.Timeout) as caught, gevent.Timeout(0.05) as parent:
                        client.moderate(["queued"], deadline=HostedModerationDeadline.after_ms(15_000))
                    assert caught.value is parent
                else:
                    with pytest.raises(HostedModerationCheckTimeoutError):
                        client.moderate(["in flight"], deadline=HostedModerationDeadline.after_ms(100))
            pool.join()
    finally:
        pool.kill()
    assert commands.call_count == (0 if unrelated_work else 1)
    assert not requests


@pytest.mark.parametrize("cooperative", [True, False], ids=["greenlet", "native"])
def test_queue_redis_retry_and_http_use_one_deadline(
    monkeypatch: pytest.MonkeyPatch,
    openai_transport: tuple[list[httpx.Request], list[httpx.Response]],
    rpm_quota: tuple[Callable[[], int], MagicMock],
    cooperative: bool,
) -> None:
    requests, responses = openai_transport
    acquire, commands = rpm_quota
    now = 0.0
    caller = gevent.getcurrent()
    monkeypatch.setattr("services.hosted_moderation_adapters.is_module_patched", lambda _name: cooperative)
    monkeypatch.setattr("services.hosted_moderation_service.monotonic", lambda: now)
    deadline = HostedModerationDeadline.after_ms(15_000)
    now += 2.0  # The batch was queued before starting admission.
    replies = iter((1_500, 0))

    def redis_reply(*_args: object) -> int:
        nonlocal now
        assert (gevent.getcurrent() is caller) is cooperative
        now += 0.25
        return next(replies)

    def wait(seconds: float) -> None:
        nonlocal now
        assert gevent.getcurrent() is caller
        now += seconds

    monkeypatch.setattr(gevent, "sleep", wait)
    commands.side_effect = redis_reply
    responses.append(httpx.Response(200, json={"results": [{"flagged": False}]}))
    assert _client(acquire_slot_ms=acquire).moderate(["batch"], deadline=deadline) == (False,)
    assert commands.call_count == 2
    (request,) = requests
    assert request.extensions["timeout"] == dict.fromkeys(("pool", "connect", "write", "read"), 11.0)


@pytest.mark.parametrize("cooperative", [True, False], ids=["greenlet", "native"])
@pytest.mark.parametrize("short_request", [False, True], ids=["check-deadline", "request-timeout"])
def test_configured_deadlines_include_the_open_response_body(
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    hosted_moderation_quota: MagicMock,
    openai_transport: tuple[list[httpx.Request], list[httpx.Response]],
    cooperative: bool,
    short_request: bool,
) -> None:
    config_overrides(
        HOSTED_OPENAI_API_KEY="server-key",
        HOSTED_MODERATION_CACHE_TTL=0,
        HOSTED_MODERATION_CHECK_TIMEOUT_MS=5_000 if short_request else 80,
        HOSTED_MODERATION_REQUEST_TIMEOUT_MS=80 if short_request else 5_000,
    )
    monkeypatch.setattr("services.hosted_moderation_adapters.is_module_patched", lambda _name: cooperative)
    requests, responses = openai_transport
    gate = get_original("_thread", "allocate_lock")()

    class SlowBody(httpx.SyncByteStream):
        closed = False

        @override
        def __iter__(self) -> Iterator[bytes]:
            if cooperative:
                gevent.sleep(3)
            else:
                assert gate.acquire(timeout=3)
                gate.release()
            yield b'{"results":[{"flagged":false}]}'

        @override
        def close(self) -> None:
            self.closed = True

    body = SlowBody()
    responses.append(httpx.Response(200, stream=body))
    service = build_platform_moderation_service()
    reason = "request timed out" if short_request else "check timed out"
    with gate, gevent.Timeout(1), pytest.raises(HostedModerationUnavailableError, match=reason):
        service.check_segments(
            AppRequestContext(tenant_id="tenant", app_id="app"),
            rule=ModerationRule(type="openai_moderation", config={"inputs_config": {"enabled": True}}),
            segments=["batch"],
            phase="input",
        )
    gevent.get_hub().threadpool.join()
    hosted_moderation_quota.assert_called_once()
    assert body.closed
    (request,) = requests
    assert all(0 < seconds <= 0.080 for seconds in request.extensions["timeout"].values())


@pytest.mark.parametrize("parent_cancels", [False, True], ids=["check-deadline", "parent-cancel"])
def test_native_http_connection_ready_after_timeout_cannot_write_the_post(
    monkeypatch: pytest.MonkeyPatch, parent_cancels: bool
) -> None:
    gate = get_original("_thread", "allocate_lock")()
    stream = httpcore.MockStream([])
    events: list[str] = []

    def connect(*_args: object, **_kwargs: object) -> httpcore.MockStream:
        events.append("connect")
        assert gate.acquire(timeout=3)
        gate.release()
        return stream

    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", connect)
    monkeypatch.setattr(stream, "write", lambda *_args, **_kwargs: events.append("write"))
    monkeypatch.setattr("services.hosted_moderation_adapters.is_module_patched", lambda _name: False)
    with httpx.Client(transport=httpx.HTTPTransport(trust_env=False)) as transport:
        monkeypatch.setattr(ssrf_module, "_get_ssrf_client", lambda _verify: transport)
        with gate:
            deadline = HostedModerationDeadline.after_ms(1_000 if parent_cancels else 100)
            expected = gevent.Timeout if parent_cancels else HostedModerationCheckTimeoutError
            with pytest.raises(expected), gevent.Timeout(0.1 if parent_cancels else 2):
                _client().moderate(["no late bytes"], deadline=deadline)
        gevent.get_hub().threadpool.join()
    assert events == ["connect"]


def test_redis_failure_is_a_miss_and_cache_writes_are_best_effort() -> None:
    cache = RedisHostedModerationVerdictCache(RedisClientWrapper(), ttl=600, hash_key=_client().cache_key)
    assert cache.lookup("tenant-1", ["one"]) == {}
    cache.store("tenant-1", {"one": False})
    assert cache.lookup("tenant-1", ["one"]) == {}
