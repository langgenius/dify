from __future__ import annotations

import json
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from unittest.mock import MagicMock, patch

import pytest
from redis import Redis
from sqlalchemy.orm import Session, sessionmaker

from constants.oauth_bearer import TOKEN_CACHE_KEY_FMT, Scope, SubjectType, TokenType
from extensions.ext_redis import RedisClientWrapper
from libs.oauth_bearer import (
    POSITIVE_TTL_SECONDS,
    BearerAuthenticator,
    InvalidBearerError,
    OAuthAccessTokenResolver,
    ResolvedRow,
    Resolver,
    _TokenTypeResolver,
    sha256_hex,
)
from libs.rate_limit import LIMIT_BEARER_PER_TOKEN, RateLimit
from models import OAuthAccessToken

"""The bearer catalog: which subject each token type serves and what it may do."""


def _row(account_id: uuid.UUID | None) -> ResolvedRow:
    return ResolvedRow(
        subject_email="who@example.com",
        subject_issuer="issuer",
        account_id=account_id,
        client_id="client",
        token_id=uuid.uuid4(),
        expires_at=datetime.now(UTC),
    )


@pytest.mark.parametrize("token_type", list(TokenType), ids=lambda t: t.value)
def test_a_row_matches_its_subject_only_when_its_account_binding_agrees(token_type: TokenType) -> None:
    """Every token type, present or future, is held to the binding its subject declares."""
    resolver = _TokenTypeResolver(OAuthAccessTokenResolver(sessionmaker(), Redis()), token_type)
    bound = token_type.subject.bound_to_account
    assert resolver._matches_subject(_row(uuid.uuid4())) is bound
    assert resolver._matches_subject(_row(None)) is not bound


def test_scope_sets_are_pinned_exactly() -> None:
    """`dfoa_` relies on the `Scope.FULL` umbrella; the explicit scopes are reserved for `dfoe_`."""
    assert SubjectType.ACCOUNT.scopes == frozenset({Scope.FULL})
    assert SubjectType.EXTERNAL_SSO.scopes == frozenset(
        {Scope.APPS_RUN, Scope.APPS_READ_PERMITTED_EXTERNAL, Scope.APPS_READ}
    )


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("dfoa_abc", TokenType.OAUTH_ACCOUNT),
        ("dfoe_abc", TokenType.OAUTH_EXTERNAL_SSO),
        ("dfp_abc", None),
        ("", None),
    ],
)
def test_for_token_classifies_by_prefix_and_refuses_the_rest(token: str, expected: TokenType | None) -> None:
    assert TokenType.for_token(token) is expected


@pytest.mark.parametrize("account_id", [None, uuid.UUID("12345678-1234-5678-1234-567812345678")])
@pytest.mark.parametrize("encoding", ["str", "bytes", "bytearray"])
def test_token_cache_round_trip(
    redis_transport: tuple[RedisClientWrapper, MagicMock], account_id: uuid.UUID | None, encoding: str
) -> None:
    row = _row(account_id)
    payload = json.dumps(row.to_cache())
    raw: str | bytes | bytearray = payload
    if encoding == "bytes":
        raw = payload.encode()
    elif encoding == "bytearray":
        raw = bytearray(payload.encode())
    redis, commands = redis_transport
    commands.return_value = raw
    resolver = OAuthAccessTokenResolver(sessionmaker(), redis)

    assert resolver.cache_get("token-hash") == row


def test_token_cache_accepts_legacy_entries_without_client_id(
    redis_transport: tuple[RedisClientWrapper, MagicMock],
) -> None:
    row = replace(_row(None), client_id=None, expires_at=None)
    payload = row.to_cache()
    del payload["client_id"]
    redis, commands = redis_transport
    commands.return_value = json.dumps(payload)
    resolver = OAuthAccessTokenResolver(sessionmaker(), redis)

    assert resolver.cache_get("token-hash") == row


def test_from_cache_reads_a_naive_cached_expiry_as_utc() -> None:
    """A cache entry written without an offset is read as UTC, so every later comparison is aware."""
    payload = _row(None).to_cache()
    payload["expires_at"] = "2020-01-01T00:00:00"

    rebuilt = ResolvedRow.from_cache(payload)

    assert rebuilt.expires_at == datetime(2020, 1, 1, tzinfo=UTC)


@pytest.mark.parametrize("raw", [None, "invalid", b"invalid", bytearray(b"invalid")])
def test_token_cache_preserves_miss_and_negative_entries(
    redis_transport: tuple[RedisClientWrapper, MagicMock], raw: str | bytes | bytearray | None
) -> None:
    redis, commands = redis_transport
    commands.return_value = raw
    resolver = OAuthAccessTokenResolver(sessionmaker(), redis)

    assert resolver.cache_get("token-hash") == (None if raw is None else "invalid")


@pytest.mark.parametrize(
    "raw",
    ["not json", "null", "[]", "42", '"text"', "{}", b"\xff"],
)
def test_token_cache_treats_malformed_payload_as_miss(
    redis_transport: tuple[RedisClientWrapper, MagicMock], raw: str | bytes
) -> None:
    redis, commands = redis_transport
    commands.return_value = raw
    resolver = OAuthAccessTokenResolver(sessionmaker(), redis)

    assert resolver.cache_get("token-hash") is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("subject_email", 42),
        ("subject_issuer", []),
        ("account_id", 42),
        ("account_id", "not a uuid"),
        ("client_id", {}),
        ("token_id", None),
        ("token_id", "not a uuid"),
        ("expires_at", 42),
        ("expires_at", "not a timestamp"),
    ],
)
def test_token_cache_treats_invalid_fields_as_miss(
    redis_transport: tuple[RedisClientWrapper, MagicMock],
    field: str,
    value: str | int | list[None] | dict[str, None] | None,
) -> None:
    """An invalid field in serialized cache data is treated as a cache miss."""
    redis, commands = redis_transport
    commands.return_value = json.dumps({**_row(None).to_cache(), field: value})
    resolver = OAuthAccessTokenResolver(sessionmaker(), redis)

    assert resolver.cache_get("token-hash") is None


def test_token_resolver_recovers_from_malformed_cache(
    sqlite_session_factory: sessionmaker[Session], redis_transport: tuple[RedisClientWrapper, MagicMock]
) -> None:
    account_id = uuid.uuid4()
    token = OAuthAccessToken(
        subject_email="who@example.com",
        subject_issuer="dify:account",
        account_id=str(account_id),
        client_id="client",
        device_label="test-device",
        prefix=TokenType.OAUTH_ACCOUNT.prefix,
        token_hash="token-hash",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    redis, commands = redis_transport
    commands.return_value = "[]"

    with sqlite_session_factory() as session:
        session.add(token)
        session.flush()
        resolver = OAuthAccessTokenResolver(lambda: session, redis).for_token_type(TokenType.OAUTH_ACCOUNT)

        resolved = resolver.resolve("token-hash")

        assert resolved is not None
        assert resolved.token_id == uuid.UUID(token.id)
        assert resolved.subject_email == token.subject_email
        assert resolved.account_id == account_id
    commands.assert_called_with(
        "SETEX", TOKEN_CACHE_KEY_FMT.format(hash="token-hash"), POSITIVE_TTL_SECONDS, json.dumps(resolved.to_cache())
    )


class _FakeRedis:
    """In-memory cache client: `get` answers what `setex` stored, so a cache hit needs no network."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    def get(self, key: str) -> str | None:
        return self.store.get(key)

    def setex(self, key: str, _ttl: int, value: str) -> None:
        self.store[key] = value

    def delete(self, *names: str) -> None:
        for name in names:
            self.store.pop(name, None)


class _FrozenClock:
    """Stand-in for the module-level `datetime` in `libs.oauth_bearer`: `now` answers one
    fixed instant, so an exact `expires_at == now` boundary can be pinned instead of raced
    against the wall clock, and `fromisoformat` still parses real timestamps.
    """

    def __init__(self, instant: datetime) -> None:
        self._instant = instant

    def now(self, tz: tzinfo | None = None) -> datetime:
        return self._instant if tz is None else self._instant.astimezone(tz)

    def fromisoformat(self, value: str) -> datetime:
        return datetime.fromisoformat(value)


def _disable_bearer_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Zero the per-token limit so `authenticate` exercises only the resolver (limit <= 0 disables it)."""
    monkeypatch.setattr(
        "libs.rate_limit.LIMIT_BEARER_PER_TOKEN",
        RateLimit(0, LIMIT_BEARER_PER_TOKEN.window, LIMIT_BEARER_PER_TOKEN.scopes),
    )


def _cache_hit_over_a_live_row(
    sqlite_session_factory: sessionmaker[Session],
    cached_expires_at: datetime | None,
) -> tuple[BearerAuthenticator, _FakeRedis, str, str]:
    """Persist one live, unexpired account-bound row and answer an authenticator whose cache
    entry for it holds `cached_expires_at` — cache and row may disagree on purpose, since the
    entry is what a 60s TTL leaves behind after the row's expiry passes.

    Precondition: `cached_expires_at` is None or a datetime (naive or aware); its ISO form is
    what the cache entry holds. The cached row is account-bound, so only `TokenType.OAUTH_ACCOUNT`
    can resolve it.
    Postcondition: authenticating the returned `token` consults that cache entry first; `row_id`
    addresses the persisted row so tests can verify whether it was hard-expired.
    """
    account_id = uuid.uuid4()
    token = f"{TokenType.OAUTH_ACCOUNT.prefix}cache-expiry"
    token_hash = sha256_hex(token)
    row = OAuthAccessToken(
        subject_email="who@example.com",
        subject_issuer="dify:account",
        account_id=str(account_id),
        client_id="client",
        device_label="test-device",
        prefix=TokenType.OAUTH_ACCOUNT.prefix,
        token_hash=token_hash,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    with sqlite_session_factory() as session:
        session.add(row)
        session.commit()
    row_id = row.id
    cached = replace(_row(account_id), token_id=uuid.UUID(row_id), expires_at=cached_expires_at)
    redis = _FakeRedis()
    redis.store[TOKEN_CACHE_KEY_FMT.format(hash=token_hash)] = json.dumps(cached.to_cache())
    resolver = OAuthAccessTokenResolver(sqlite_session_factory, redis)
    return _authenticator_with(resolver.for_token_type(TokenType.OAUTH_ACCOUNT)), redis, token, row_id


def _assert_row_hard_expired(sqlite_session_factory: sessionmaker[Session], row_id: str) -> None:
    """The CAS flip is the observable half of a hard expiry: revoked once, hash dropped."""
    with sqlite_session_factory() as verify:
        stored = verify.get(OAuthAccessToken, row_id)
        assert stored is not None
        assert stored.revoked_at is not None
        assert stored.token_hash is None


def _assert_row_still_live(sqlite_session_factory: sessionmaker[Session], row_id: str) -> None:
    with sqlite_session_factory() as verify:
        stored = verify.get(OAuthAccessToken, row_id)
        assert stored is not None
        assert stored.revoked_at is None


def _cache_entry(redis: _FakeRedis, token: str) -> str | None:
    return redis.store.get(TOKEN_CACHE_KEY_FMT.format(hash=sha256_hex(token)))


def test_an_expired_cache_hit_hard_expires_the_row_and_refuses_the_bearer(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A cache entry can outlive its row's expiry inside the positive TTL, so the hit itself is
    checked against `expires_at`: refuse, hard-expire the row, and mark the entry negative.
    """
    expired = datetime.now(UTC) - timedelta(seconds=1)
    auth, redis, token, row_id = _cache_hit_over_a_live_row(sqlite_session_factory, expired)
    _disable_bearer_rate_limit(monkeypatch)

    with pytest.raises(InvalidBearerError):
        auth.authenticate(token)

    _assert_row_hard_expired(sqlite_session_factory, row_id)
    assert _cache_entry(redis, token) == "invalid"


def test_a_naive_cache_expiry_in_the_past_is_read_as_utc_and_refused(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A cached expiry without an offset must not slip through on an impossible comparison —
    it is read as UTC and refused like any other expired hit.
    """
    naive_past = (datetime.now(UTC) - timedelta(seconds=1)).replace(tzinfo=None)
    auth, redis, token, row_id = _cache_hit_over_a_live_row(sqlite_session_factory, naive_past)
    _disable_bearer_rate_limit(monkeypatch)

    with pytest.raises(InvalidBearerError):
        auth.authenticate(token)

    _assert_row_hard_expired(sqlite_session_factory, row_id)
    assert _cache_entry(redis, token) == "invalid"


def test_a_naive_cache_expiry_in_the_future_is_read_as_utc_and_admitted(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A future cached expiry without an offset is admitted as UTC, and the published context
    carries the aware instant (aware == naive compares False, so equality proves awareness).
    """
    naive_future = (datetime.now(UTC) + timedelta(hours=1)).replace(tzinfo=None)
    auth, redis, token, row_id = _cache_hit_over_a_live_row(sqlite_session_factory, naive_future)
    _disable_bearer_rate_limit(monkeypatch)

    ctx = auth.authenticate(token)

    assert ctx.expires_at == naive_future.replace(tzinfo=UTC)
    _assert_row_still_live(sqlite_session_factory, row_id)
    assert _cache_entry(redis, token) != "invalid"


def test_a_cache_hit_at_the_exact_instant_of_expiry_is_refused(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Expiry is inclusive: a hit whose `expires_at` equals `now` is already expired."""
    instant = datetime.now(UTC)
    auth, redis, token, row_id = _cache_hit_over_a_live_row(sqlite_session_factory, instant)
    _disable_bearer_rate_limit(monkeypatch)
    monkeypatch.setattr("libs.oauth_bearer.datetime", _FrozenClock(instant))

    with pytest.raises(InvalidBearerError):
        auth.authenticate(token)

    _assert_row_hard_expired(sqlite_session_factory, row_id)
    assert _cache_entry(redis, token) == "invalid"


def test_a_cache_hit_without_an_expiry_is_admitted(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`expires_at=None` on the cache hit means the row never expires: admit it and leave the
    row and the cache entry untouched.
    """
    auth, redis, token, row_id = _cache_hit_over_a_live_row(sqlite_session_factory, None)
    _disable_bearer_rate_limit(monkeypatch)

    ctx = auth.authenticate(token)

    assert ctx.expires_at is None
    _assert_row_still_live(sqlite_session_factory, row_id)
    assert _cache_entry(redis, token) != "invalid"


_CACHED_OFFSETS: list[timezone] = [timezone(timedelta(hours=-8)), timezone(timedelta(hours=5, minutes=30))]


@pytest.mark.parametrize("offset", _CACHED_OFFSETS, ids=str)
def test_an_offset_aware_cache_expiry_in_the_past_is_converted_to_utc_and_refused(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    offset: timezone,
) -> None:
    """A cached expiry stamped in a non-UTC offset is refused once its UTC instant has passed:
    converting (not relabeling) the UTC+05:30 wall time back lands before the frozen `now`,
    while relabeling it as UTC would land 5.5 hours ahead and admit an expired token.
    """
    instant = datetime.now(UTC)
    expired = (instant - timedelta(seconds=1)).astimezone(offset)
    auth, redis, token, row_id = _cache_hit_over_a_live_row(sqlite_session_factory, expired)
    _disable_bearer_rate_limit(monkeypatch)
    monkeypatch.setattr("libs.oauth_bearer.datetime", _FrozenClock(instant))

    with pytest.raises(InvalidBearerError):
        auth.authenticate(token)

    _assert_row_hard_expired(sqlite_session_factory, row_id)
    assert _cache_entry(redis, token) == "invalid"


@pytest.mark.parametrize("offset", _CACHED_OFFSETS, ids=str)
def test_an_offset_aware_cache_expiry_in_the_future_is_converted_to_utc_and_admitted(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    offset: timezone,
) -> None:
    """A cached expiry stamped in a non-UTC offset is admitted at its original instant, published
    as aware UTC: converting (not relabeling) the UTC-08:00 wall time back lands after the frozen
    `now`, while relabeling it as UTC would land 8 hours earlier and refuse a live token.
    """
    instant = datetime.now(UTC)
    expected = instant + timedelta(seconds=60)
    future = expected.astimezone(offset)
    auth, redis, token, row_id = _cache_hit_over_a_live_row(sqlite_session_factory, future)
    _disable_bearer_rate_limit(monkeypatch)
    monkeypatch.setattr("libs.oauth_bearer.datetime", _FrozenClock(instant))

    ctx = auth.authenticate(token)

    assert ctx.expires_at == expected
    assert ctx.expires_at is not None
    assert ctx.expires_at.tzinfo is UTC
    _assert_row_still_live(sqlite_session_factory, row_id)
    assert _cache_entry(redis, token) != "invalid"


def _authenticator_with(resolver: Resolver) -> BearerAuthenticator:
    return BearerAuthenticator({TokenType.OAUTH_ACCOUNT: resolver})


# spec: knowledge-agent-access/revoked-or-unknown-token
@patch("libs.oauth_bearer.enforce_bearer_rate_limit")
def test_rate_limit_called_before_resolve(rl: MagicMock, monkeypatch: pytest.MonkeyPatch) -> None:
    call_order: list[str] = []
    rl.side_effect = lambda _h: call_order.append("rl")
    resolver = OAuthAccessTokenResolver(sessionmaker(), Redis())
    monkeypatch.setattr(resolver, "cache_get", lambda _h: call_order.append("resolve") or "invalid")
    auth = _authenticator_with(resolver.for_token_type(TokenType.OAUTH_ACCOUNT))

    with pytest.raises(InvalidBearerError):
        auth.authenticate("dfoa_xyz")

    assert call_order == ["rl", "resolve"], f"expected rl before resolve, got {call_order}"


# An unknown prefix is refused before the rate limit; a known prefix is rate limited, then refused.
@pytest.mark.parametrize(
    ("token", "rate_limited"),
    [("zzz_xyz", False), ("dfoa_revoked", True)],
    ids=["unknown prefix", "revoked"],
)
@patch("libs.oauth_bearer.enforce_bearer_rate_limit")
def test_every_refusal_raises_the_generic_invalid_bearer(
    rl: MagicMock, token: str, rate_limited: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolver = OAuthAccessTokenResolver(sessionmaker(), Redis())
    monkeypatch.setattr(resolver, "cache_get", lambda _h: "invalid")
    auth = _authenticator_with(resolver.for_token_type(TokenType.OAUTH_ACCOUNT))
    with pytest.raises(InvalidBearerError) as exc:
        auth.authenticate(token)
    assert str(exc.value) == "invalid_bearer"
    assert rl.called is rate_limited
