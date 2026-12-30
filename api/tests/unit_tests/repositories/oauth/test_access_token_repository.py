"""Bearer rows: the lookup with the ``auth:token:{hash}`` entry it shares with the enterprise Go server, and an
account's sessions."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker

from constants.oauth_bearer import TokenType
from models.account import Account, AccountStatus
from models.oauth import OAuthAccessToken, OAuthGrant
from repositories.oauth.access_token_repository import (
    NEGATIVE_TTL_SECONDS,
    POSITIVE_TTL_SECONDS,
    USE_RECORD_INTERVAL_SECONDS,
    SQLAlchemyOAuthAccessTokenRepository,
)
from repositories.oauth.token_cache import TOKEN_CACHE_KEY_FMT
from services.authorization_server.contracts import StoredToken

TOKEN_HASH = "token-hash"
KEY = TOKEN_CACHE_KEY_FMT.format(hash=TOKEN_HASH)
CREATED_AT = datetime(2026, 1, 2, tzinfo=UTC)
# Far ahead: a cached entry past its expiry is read from the database.
EXPIRES_AT = datetime(2099, 1, 1, tzinfo=UTC)
# Fixed, not computed: a parametrize value is part of the test id, which every xdist worker must agree on.
PAST = datetime(2000, 1, 1, tzinfo=UTC)


def _entry(
    account_id: str | None,
    token_id: str,
    *,
    created_at: datetime = CREATED_AT,
    expires_at: datetime | None = EXPIRES_AT,
) -> dict[str, object]:
    """A positive entry as Dify writes it; the key order is the bytes the Go server reads."""
    return {
        "subject_email": "who@example.com",
        "subject_issuer": "issuer",
        "account_id": account_id,
        "client_id": "client",
        "token_id": token_id,
        "created_at": created_at.isoformat(),
        "expires_at": expires_at.isoformat() if expires_at else None,
        "grant_id": None,
    }


def _cached(account_id: str | None, token_id: str) -> StoredToken:
    """What a hit on ``_entry`` stands for: the entry does not hold the prefix or a grant."""
    return StoredToken(
        token_id=token_id,
        prefix=None,
        account_id=account_id,
        subject_email="who@example.com",
        subject_issuer="issuer",
        client_id="client",
        created_at=CREATED_AT,
        expires_at=EXPIRES_AT,
        grant=None,
    )


class FakeTokenCache:
    """The token cache's Redis commands: ``get`` answers ``stored``; every command is recorded in ``sent``."""

    def __init__(self, stored: str | bytes | bytearray | None = None) -> None:
        self.stored = stored
        self.sent: list[tuple[object, ...]] = []
        self.held: set[str] = set()

    def get(self, name: str, /) -> str | bytes | bytearray | None:
        self.sent.append(("GET", name))
        return self.stored

    def setex(self, name: str, time: int, value: str, /) -> None:
        self.sent.append(("SETEX", name, time, value))

    def delete(self, *names: str | bytes) -> int:
        self.sent.append(("DEL", *names))
        return len(names)

    def set(self, name: str, value: str, /, *, ex: int, nx: bool) -> bool | None:
        """``SET NX``: only the first set of a key holds it."""
        self.sent.append(("SET", name, value, ex))
        if nx and name in self.held:
            return None
        self.held.add(name)
        return True

    def commands(self) -> list[object]:
        return [sent[0] for sent in self.sent]


def _lookup(
    session_maker: sessionmaker[Session], redis: FakeTokenCache | None = None
) -> SQLAlchemyOAuthAccessTokenRepository:
    # Account sessions never touch the token cache.
    return SQLAlchemyOAuthAccessTokenRepository(session_factory=session_maker, redis_client=redis or FakeTokenCache())


def _seed(session_maker: sessionmaker[Session], *, expires_at: datetime, grant: OAuthGrant | None = None) -> str:
    """A live account row under ``TOKEN_HASH``, bound to ``grant`` when given; returns the row id."""
    with session_maker.begin() as session:
        account = Account(name="Who", email="who@example.com", status=AccountStatus.ACTIVE)
        session.add(account)
        session.flush()
        if grant is not None:
            grant.account_id = account.id
            session.add(grant)
            session.flush()
        row = OAuthAccessToken(
            subject_email="who@example.com",
            subject_issuer="dify:account",
            account_id=account.id,
            client_id="client",
            device_label="test-device",
            prefix=TokenType.OAUTH_ACCOUNT.prefix,
            token_hash=TOKEN_HASH,
            expires_at=expires_at,
            grant_id=grant.id if grant else None,
        )
        session.add(row)
        session.flush()
        return row.id


@pytest.mark.parametrize("account_id", [None, "12345678-1234-5678-1234-567812345678"])
def test_token_cache_round_trip(account_id: str | None) -> None:
    token_id = str(uuid4())
    redis = FakeTokenCache(json.dumps(_entry(account_id, token_id)).encode())

    assert _lookup(sessionmaker(), redis).find_live(TOKEN_HASH) == _cached(account_id, token_id)


@pytest.mark.parametrize("raw", ["invalid", b"invalid"])
def test_token_cache_negative_entry_is_answered_without_the_database(raw: str | bytes) -> None:
    redis = FakeTokenCache(raw)

    # An unbound session maker: reading the database would raise.
    assert _lookup(sessionmaker(), redis).find_live(TOKEN_HASH) is None
    assert redis.commands() == ["GET"]


@pytest.mark.parametrize("raw", [None, "not json"])
def test_token_cache_treats_a_miss_or_malformed_payload_as_a_miss(
    sqlite_session_factory: sessionmaker[Session],
    raw: str | None,
) -> None:
    redis = FakeTokenCache(raw)

    assert _lookup(sqlite_session_factory, redis).find_live(TOKEN_HASH) is None
    assert redis.sent[-1] == ("SETEX", KEY, NEGATIVE_TTL_SECONDS, "invalid")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("subject_email", 42),
        ("token_id", "not a uuid"),
        ("created_at", "not a timestamp"),
        ("created_at", None),
        ("expires_at", "not a timestamp"),
        ("expires_at", PAST.isoformat()),
        ("grant_id", "8f9c2f5e-0000-4000-8000-000000000000"),
    ],
)
def test_token_cache_treats_invalid_fields_as_miss(
    sqlite_session_factory: sessionmaker[Session],
    field: str,
    value: str | int,
) -> None:
    """An invalid field, or an expiry that has passed, in serialized cache data is treated as a cache miss."""
    redis = FakeTokenCache(json.dumps({**_entry(None, str(uuid4())), field: value}))

    assert _lookup(sqlite_session_factory, redis).find_live(TOKEN_HASH) is None
    assert redis.sent[-1] == ("SETEX", KEY, NEGATIVE_TTL_SECONDS, "invalid")


def test_token_lookup_recovers_from_malformed_cache(sqlite_session_factory: sessionmaker[Session]) -> None:
    expires_at = datetime.now(UTC) + timedelta(hours=1)
    token_id = _seed(sqlite_session_factory, expires_at=expires_at)
    redis = FakeTokenCache("[]")

    found = _lookup(sqlite_session_factory, redis).find_live(TOKEN_HASH)

    assert found is not None
    assert (found.token_id, found.prefix, found.grant) == (token_id, TokenType.OAUTH_ACCOUNT.prefix, None)
    entry = {
        "subject_email": "who@example.com",
        "subject_issuer": "dify:account",
        "account_id": found.account_id,
        "client_id": "client",
        "token_id": token_id,
        "created_at": found.created_at.isoformat(),
        "expires_at": expires_at.isoformat(),
        "grant_id": None,
    }
    assert redis.sent[-1] == ("SETEX", KEY, POSITIVE_TTL_SECONDS, json.dumps(entry))


def test_an_expired_row_is_revoked_and_cached_as_invalid(sqlite_session_factory: sessionmaker[Session]) -> None:
    token_id = _seed(sqlite_session_factory, expires_at=datetime.now(UTC) - timedelta(seconds=1))
    redis = FakeTokenCache()

    assert _lookup(sqlite_session_factory, redis).find_live(TOKEN_HASH) is None

    with sqlite_session_factory() as session:
        row = session.get(OAuthAccessToken, token_id)
        assert row is not None
        assert (row.revoked_at is not None, row.token_hash) == (True, None)
    assert redis.sent[-1] == ("SETEX", KEY, NEGATIVE_TTL_SECONDS, "invalid")


def test_an_expired_cache_hit_over_an_expired_row_hard_expires_the_row(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """A cache entry can outlive its row's expiry inside the positive TTL, so the hit is not
    trusted past ``expires_at``: fall back to the DB, hard-expire the row, and mark negative.
    """
    expired = datetime.now(UTC) - timedelta(seconds=1)
    token_id = _seed(sqlite_session_factory, expires_at=expired)
    redis = FakeTokenCache(json.dumps(_entry(None, token_id, expires_at=expired)))

    assert _lookup(sqlite_session_factory, redis).find_live(TOKEN_HASH) is None

    with sqlite_session_factory() as session:
        row = session.get(OAuthAccessToken, token_id)
        assert row is not None
        assert (row.revoked_at is not None, row.token_hash) == (True, None)
    assert redis.sent[-1] == ("SETEX", KEY, NEGATIVE_TTL_SECONDS, "invalid")


def test_a_naive_cache_expiry_in_the_past_is_read_as_utc_and_refused(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """A cached expiry without an offset is read as UTC and refused when expired."""
    naive_past = (datetime.now(UTC) - timedelta(seconds=1)).replace(tzinfo=None)
    token_id = _seed(sqlite_session_factory, expires_at=naive_past)
    redis = FakeTokenCache(json.dumps(_entry(None, token_id, expires_at=naive_past)))

    assert _lookup(sqlite_session_factory, redis).find_live(TOKEN_HASH) is None

    with sqlite_session_factory() as session:
        row = session.get(OAuthAccessToken, token_id)
        assert row is not None
        assert (row.revoked_at is not None, row.token_hash) == (True, None)
    assert redis.sent[-1] == ("SETEX", KEY, NEGATIVE_TTL_SECONDS, "invalid")


def test_a_naive_cache_expiry_in_the_future_is_normalized_to_aware_utc_and_admitted() -> None:
    """A future cached expiry without an offset is admitted as aware UTC without hitting DB."""
    naive_future = (datetime.now(UTC) + timedelta(hours=1)).replace(tzinfo=None)
    naive_created = CREATED_AT.replace(tzinfo=None)
    token_id = str(uuid4())
    redis = FakeTokenCache(json.dumps(_entry(None, token_id, created_at=naive_created, expires_at=naive_future)))

    found = _lookup(sessionmaker(), redis).find_live(TOKEN_HASH)

    assert found is not None
    assert found.created_at == CREATED_AT
    assert found.created_at.tzinfo is UTC
    assert found.expires_at == naive_future.replace(tzinfo=UTC)
    assert found.expires_at is not None
    assert found.expires_at.tzinfo is UTC
    assert redis.commands() == ["GET"]


def test_a_cache_hit_at_the_exact_instant_of_expiry_is_refused(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Expiry is inclusive: a hit whose ``expires_at`` equals ``now`` is already expired."""
    instant = datetime.now(UTC)
    token_id = _seed(sqlite_session_factory, expires_at=instant)
    redis = FakeTokenCache(json.dumps(_entry(None, token_id, expires_at=instant)))
    monkeypatch.setattr("repositories.oauth.access_token_repository.utc_now", lambda: instant)

    assert _lookup(sqlite_session_factory, redis).find_live(TOKEN_HASH) is None

    with sqlite_session_factory() as session:
        row = session.get(OAuthAccessToken, token_id)
        assert row is not None
        assert (row.revoked_at is not None, row.token_hash) == (True, None)
    assert redis.sent[-1] == ("SETEX", KEY, NEGATIVE_TTL_SECONDS, "invalid")


def test_a_cache_hit_without_an_expiry_is_admitted() -> None:
    """``expires_at=None`` on the cache hit means the row never expires: admit from cache."""
    token_id = str(uuid4())
    redis = FakeTokenCache(json.dumps(_entry(None, token_id, expires_at=None)))

    found = _lookup(sessionmaker(), redis).find_live(TOKEN_HASH)

    assert found is not None
    assert found.expires_at is None
    assert redis.commands() == ["GET"]


_CACHED_OFFSETS: list[timezone] = [timezone(timedelta(hours=-8)), timezone(timedelta(hours=5, minutes=30))]


@pytest.mark.parametrize("offset", _CACHED_OFFSETS, ids=str)
def test_an_offset_aware_cache_expiry_in_the_past_is_converted_to_utc_and_refused(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    offset: timezone,
) -> None:
    """A cached expiry stamped in a non-UTC offset is refused once its UTC instant has passed."""
    instant = datetime.now(UTC)
    expired = (instant - timedelta(seconds=1)).astimezone(offset)
    token_id = _seed(sqlite_session_factory, expires_at=instant - timedelta(seconds=1))
    redis = FakeTokenCache(json.dumps(_entry(None, token_id, expires_at=expired)))
    monkeypatch.setattr("repositories.oauth.access_token_repository.utc_now", lambda: instant)

    assert _lookup(sqlite_session_factory, redis).find_live(TOKEN_HASH) is None

    with sqlite_session_factory() as session:
        row = session.get(OAuthAccessToken, token_id)
        assert row is not None
        assert (row.revoked_at is not None, row.token_hash) == (True, None)
    assert redis.sent[-1] == ("SETEX", KEY, NEGATIVE_TTL_SECONDS, "invalid")


@pytest.mark.parametrize("offset", _CACHED_OFFSETS, ids=str)
def test_an_offset_aware_cache_expiry_in_the_future_is_converted_to_utc_and_admitted(
    monkeypatch: pytest.MonkeyPatch,
    offset: timezone,
) -> None:
    """A cached expiry stamped in a non-UTC offset is admitted at its UTC instant."""
    instant = datetime.now(UTC)
    expected = instant + timedelta(seconds=60)
    future = expected.astimezone(offset)
    token_id = str(uuid4())
    redis = FakeTokenCache(json.dumps(_entry(None, token_id, expires_at=future)))
    monkeypatch.setattr("repositories.oauth.access_token_repository.utc_now", lambda: instant)

    found = _lookup(sessionmaker(), redis).find_live(TOKEN_HASH)

    assert found is not None
    assert found.expires_at == expected
    assert found.expires_at is not None
    assert found.expires_at.tzinfo is UTC
    assert redis.commands() == ["GET"]


def test_a_stale_expiry_never_retires_the_token_a_refresh_just_rotated_in(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A lookup reads the expired bearer; a refresh rotates the row before the lookup retires it."""
    token_id = _seed(sqlite_session_factory, expires_at=datetime.now(UTC) - timedelta(seconds=1))
    fresh_expiry = datetime.now(UTC) + timedelta(hours=1)
    retire = SQLAlchemyOAuthAccessTokenRepository._hard_expire

    def refresh_first(
        repo: SQLAlchemyOAuthAccessTokenRepository, session: Session, row_id: str, token_hash: str
    ) -> None:
        with sqlite_session_factory.begin() as other:
            rotated = other.get_one(OAuthAccessToken, row_id)
            rotated.token_hash = "rotated-hash"
            rotated.expires_at = fresh_expiry
        retire(repo, session, row_id, token_hash)

    monkeypatch.setattr(SQLAlchemyOAuthAccessTokenRepository, "_hard_expire", refresh_first)

    assert _lookup(sqlite_session_factory).find_live(TOKEN_HASH) is None

    with sqlite_session_factory() as session:
        row = session.get_one(OAuthAccessToken, token_id)
        assert (row.token_hash, row.revoked_at) == ("rotated-hash", None)


@pytest.mark.parametrize(
    "ended",
    [
        {"revoked_at": PAST},
        {"expires_at": PAST},
    ],
    ids=["revoked", "expired"],
)
def test_a_row_whose_grant_has_ended_is_not_live_and_not_cached(
    sqlite_session_factory: sessionmaker[Session],
    ended: dict[str, datetime],
) -> None:
    grant = OAuthGrant(
        tenant_id=None, account_id="", resource="/openapi/v1/mcp", kind="oauth", name="Claude", scope="openapi:read"
    )
    for field, value in ended.items():
        setattr(grant, field, value)
    _seed(sqlite_session_factory, expires_at=datetime.now(UTC) + timedelta(hours=1), grant=grant)
    redis = FakeTokenCache()

    assert _lookup(sqlite_session_factory, redis).find_live(TOKEN_HASH) is None
    assert redis.commands() == ["GET"]


ACCOUNT_ID = "11111111-1111-1111-1111-111111111111"
OTHER_ACCOUNT_ID = "22222222-2222-2222-2222-222222222222"
TOKEN_ID = "33333333-3333-3333-3333-333333333333"
OTHER_TOKEN_ID = "44444444-4444-4444-4444-444444444444"
NOW = datetime(2026, 8, 25, 12, tzinfo=UTC)


def _token(
    *,
    token_id: str = TOKEN_ID,
    account_id: str | None = ACCOUNT_ID,
    token_hash: str | None = "live-hash",
    expires_at: datetime | None = None,
    revoked_at: datetime | None = None,
    created_at: datetime | None = None,
) -> OAuthAccessToken:
    token = OAuthAccessToken(
        subject_email="user@example.com",
        subject_issuer="dify:account" if account_id is not None else "https://idp.example.com",
        account_id=account_id,
        client_id="difyctl",
        device_label="test-device",
        prefix="dfoa_" if account_id is not None else "dfoe_",
        token_hash=token_hash,
        expires_at=expires_at or NOW + timedelta(days=1),
        revoked_at=revoked_at,
    )
    token.id = token_id
    if created_at is not None:
        token.created_at = created_at
    return token


@pytest.mark.parametrize("sqlite_session", [(OAuthAccessToken,)], indirect=True)
def test_list_active_is_account_scoped_and_database_paginated(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    sqlite_session.add_all(
        [
            _token(token_id=TOKEN_ID, created_at=NOW - timedelta(minutes=1)),
            _token(token_id=OTHER_TOKEN_ID, created_at=NOW - timedelta(minutes=2)),
            _token(
                token_id="55555555-5555-5555-5555-555555555555",
                expires_at=NOW - timedelta(seconds=1),
            ),
            _token(
                token_id="66666666-6666-6666-6666-666666666666",
                token_hash=None,
                revoked_at=NOW - timedelta(seconds=1),
            ),
            _token(token_id="77777777-7777-7777-7777-777777777777", account_id=OTHER_ACCOUNT_ID),
            _token(token_id="88888888-8888-8888-8888-888888888888", account_id=None),
        ]
    )
    sqlite_session.commit()
    repository = _lookup(sqlite_session_factory)

    total, rows = repository.list_active(account_id=ACCOUNT_ID, active_at=NOW, offset=1, limit=1)

    assert total == 2
    assert [row.id for row in rows] == [OTHER_TOKEN_ID]


@pytest.mark.parametrize("sqlite_session", [(OAuthAccessToken,)], indirect=True)
def test_revoke_returns_hash_and_persists_revocation(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    sqlite_session.add(_token())
    sqlite_session.commit()
    repository = _lookup(sqlite_session_factory)

    result = repository.revoke(account_id=ACCOUNT_ID, token_id=TOKEN_ID, revoked_at=NOW)

    assert result.owned is True
    assert result.token_hash == "live-hash"
    sqlite_session.expire_all()
    persisted = sqlite_session.get(OAuthAccessToken, TOKEN_ID)
    assert persisted is not None
    assert persisted.token_hash is None
    assert persisted.revoked_at is not None


@pytest.mark.parametrize("sqlite_session", [(OAuthAccessToken,)], indirect=True)
def test_revoke_is_idempotent_for_an_owned_session(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    sqlite_session.add(_token(token_hash=None, revoked_at=NOW - timedelta(minutes=1)))
    sqlite_session.commit()
    repository = _lookup(sqlite_session_factory)

    result = repository.revoke(account_id=ACCOUNT_ID, token_id=TOKEN_ID, revoked_at=NOW)

    assert result.owned is True
    assert result.token_hash is None


@pytest.mark.parametrize("sqlite_session", [(OAuthAccessToken,)], indirect=True)
def test_revoke_does_not_disclose_another_accounts_session(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    sqlite_session.add(_token(account_id=OTHER_ACCOUNT_ID))
    sqlite_session.commit()
    repository = _lookup(sqlite_session_factory)

    result = repository.revoke(account_id=ACCOUNT_ID, token_id=TOKEN_ID, revoked_at=NOW)

    assert result.owned is False
    assert result.token_hash is None
    sqlite_session.expire_all()
    persisted = sqlite_session.get(OAuthAccessToken, TOKEN_ID)
    assert persisted is not None
    assert persisted.token_hash == "live-hash"


@pytest.mark.parametrize(
    ("token_hash", "revoked_at", "expires_at"),
    [
        pytest.param("retained-hash", NOW - timedelta(seconds=1), NOW + timedelta(days=1), id="revoked-with-hash"),
        pytest.param(None, None, NOW + timedelta(days=1), id="unhashed-not-revoked"),
        pytest.param("expired-hash", None, NOW, id="exact-expiry"),
    ],
)
def test_list_active_excludes_each_inactive_state_independently(
    sqlite_session_factory: sessionmaker[Session],
    token_hash: str | None,
    revoked_at: datetime | None,
    expires_at: datetime,
) -> None:
    """Each inactive condition must exclude a committed token while preserving a just-unexpired control."""
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _token(token_id=TOKEN_ID, expires_at=NOW + timedelta(microseconds=1)),
                _token(token_id=OTHER_TOKEN_ID, token_hash=token_hash, revoked_at=revoked_at, expires_at=expires_at),
            ]
        )

    total, rows = _lookup(sqlite_session_factory).list_active(account_id=ACCOUNT_ID, active_at=NOW, offset=0, limit=20)

    assert total == 1
    assert [row.id for row in rows] == [TOKEN_ID]


def test_list_active_pages_tied_timestamps_without_duplicates_or_omissions(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """With tied creation times and a foreign-account decoy, paging returns every owned session once."""
    token_ids = [
        "55555555-5555-4555-8555-555555555555",
        "33333333-3333-4333-8333-333333333333",
        "44444444-4444-4444-8444-444444444444",
    ]
    with sqlite_session_factory.begin() as session:
        session.add_all([_token(token_id=token_id, created_at=NOW) for token_id in token_ids])
        session.add(
            _token(token_id="66666666-6666-4666-8666-666666666666", account_id=OTHER_ACCOUNT_ID, created_at=NOW)
        )
    repository = _lookup(sqlite_session_factory)

    pages = [
        repository.list_active(account_id=ACCOUNT_ID, active_at=NOW, offset=offset, limit=1) for offset in range(4)
    ]

    assert [total for total, _rows in pages] == [3, 3, 3, 3]
    assert [[row.id for row in rows] for _total, rows in pages] == [
        ["55555555-5555-4555-8555-555555555555"],
        ["44444444-4444-4444-8444-444444444444"],
        ["33333333-3333-4333-8333-333333333333"],
        [],
    ]


def test_revocation_disappears_from_listing_and_replay_preserves_audit_time(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Revoking twice removes only the target from listing and retains its first revocation timestamp."""
    with sqlite_session_factory.begin() as session:
        session.add_all([_token(), _token(token_id=OTHER_TOKEN_ID)])
    repository = _lookup(sqlite_session_factory)
    before_total, before = repository.list_active(account_id=ACCOUNT_ID, active_at=NOW, offset=0, limit=20)
    assert before_total == 2
    assert {row.id for row in before} == {TOKEN_ID, OTHER_TOKEN_ID}

    revoked = repository.revoke(account_id=ACCOUNT_ID, token_id=TOKEN_ID, revoked_at=NOW)
    replay = repository.revoke(account_id=ACCOUNT_ID, token_id=TOKEN_ID, revoked_at=NOW + timedelta(minutes=1))
    after_total, after = repository.list_active(account_id=ACCOUNT_ID, active_at=NOW, offset=0, limit=20)

    assert (revoked.owned, revoked.token_hash) == (True, "live-hash")
    assert (replay.owned, replay.token_hash) == (True, None)
    assert after_total == 1
    assert [row.id for row in after] == [OTHER_TOKEN_ID]
    with sqlite_session_factory() as session:
        record = session.get(OAuthAccessToken, TOKEN_ID)
        sibling = session.get(OAuthAccessToken, OTHER_TOKEN_ID)
        assert record is not None
        assert sibling is not None
        assert record.revoked_at is not None
        assert record.revoked_at.replace(tzinfo=UTC) == NOW
        assert record.token_hash is None
        assert (sibling.revoked_at, sibling.token_hash) == (None, "live-hash")


def _last_used(session_maker: sessionmaker[Session], token_id: str) -> tuple[datetime | None, datetime | None]:
    with session_maker() as session:
        token = session.get_one(OAuthAccessToken, token_id)
        grant = session.get(OAuthGrant, token.grant_id) if token.grant_id else None
        return token.last_used_at, grant.last_used_at if grant else None


# spec: knowledge-agent-access/last-use-is-updated-sparingly
def test_a_use_is_recorded_on_the_token_and_its_grant_once_per_window(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    grant = OAuthGrant(
        tenant_id=None, account_id="", resource="/openapi/v1/mcp", kind="oauth", name="Claude", scope="openapi:read"
    )
    token_id = _seed(sqlite_session_factory, expires_at=EXPIRES_AT, grant=grant)
    first, second = datetime(2026, 12, 11, 10, 0), datetime(2026, 12, 11, 10, 1)
    clock = iter([first, second])
    redis = FakeTokenCache()
    repository = SQLAlchemyOAuthAccessTokenRepository(
        session_factory=sqlite_session_factory, redis_client=redis, clock=lambda: next(clock)
    )
    with sqlite_session_factory() as session:
        grant_id = session.get_one(OAuthAccessToken, token_id).grant_id

    repository.record_use(token_id=token_id, grant_id=grant_id)
    repository.record_use(token_id=token_id, grant_id=grant_id)

    assert _last_used(sqlite_session_factory, token_id) == (first, first)
    assert {sent[3] for sent in redis.sent if sent[0] == "SET"} == {USE_RECORD_INTERVAL_SECONDS}


def test_a_use_of_a_token_without_a_grant_is_recorded_on_the_token(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    token_id = _seed(sqlite_session_factory, expires_at=EXPIRES_AT)
    used = datetime(2026, 12, 11, 10, 0)
    repository = SQLAlchemyOAuthAccessTokenRepository(
        session_factory=sqlite_session_factory, redis_client=FakeTokenCache(), clock=lambda: used
    )

    repository.record_use(token_id=token_id, grant_id=None)

    assert _last_used(sqlite_session_factory, token_id) == (used, None)
