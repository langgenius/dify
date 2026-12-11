"""Bearer rows: the lookup with the ``auth:token:{hash}`` entry it shares with the enterprise Go server, and an
account's sessions."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker

from constants.oauth_bearer import TokenType
from extensions.ext_redis import RedisClientWrapper
from models.account import Account, AccountStatus
from models.oauth import OAuthAccessToken, OAuthGrant
from repositories.oauth.access_token_repository import (
    NEGATIVE_TTL_SECONDS,
    POSITIVE_TTL_SECONDS,
    SQLAlchemyOAuthAccessTokenRepository,
)
from repositories.oauth.token_cache import TOKEN_CACHE_KEY_FMT
from services.authorization_server.contracts import StoredToken

TOKEN_HASH = "token-hash"
KEY = TOKEN_CACHE_KEY_FMT.format(hash=TOKEN_HASH)
# Far ahead: a cached entry past its expiry is read from the database.
EXPIRES_AT = datetime(2099, 1, 1, tzinfo=UTC)
# Account sessions never touch the token cache.
UNUSED_CACHE = RedisClientWrapper()
# Fixed, not computed: a parametrize value is part of the test id, which every xdist worker must agree on.
PAST = datetime(2000, 1, 1, tzinfo=UTC)


def _entry(account_id: str | None, token_id: str) -> dict[str, object]:
    """A positive entry as Dify writes it; the key order is the bytes the Go server reads."""
    return {
        "subject_email": "who@example.com",
        "subject_issuer": "issuer",
        "account_id": account_id,
        "client_id": "client",
        "token_id": token_id,
        "expires_at": EXPIRES_AT.isoformat(),
        "grant_id": None,
    }


def _cached(account_id: str | None, token_id: str, *, client_id: str | None = "client") -> StoredToken:
    """What a hit on ``_entry`` stands for: the entry does not hold the prefix or a grant."""
    return StoredToken(
        token_id=token_id,
        prefix=None,
        account_id=account_id,
        subject_email="who@example.com",
        subject_issuer="issuer",
        client_id=client_id,
        expires_at=EXPIRES_AT,
        grant=None,
    )


def _commands_sent(commands: MagicMock) -> list[object]:
    return [sent.args[0] for sent in commands.call_args_list]


def _lookup(
    session_maker: sessionmaker[Session], redis: RedisClientWrapper = UNUSED_CACHE
) -> SQLAlchemyOAuthAccessTokenRepository:
    return SQLAlchemyOAuthAccessTokenRepository(session_factory=session_maker, redis_client=redis)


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
@pytest.mark.parametrize("encoding", ["str", "bytes", "bytearray"])
def test_token_cache_round_trip(
    redis_transport: tuple[RedisClientWrapper, MagicMock], account_id: str | None, encoding: str
) -> None:
    token_id = str(uuid4())
    payload = json.dumps(_entry(account_id, token_id))
    raw: str | bytes | bytearray = payload
    if encoding == "bytes":
        raw = payload.encode()
    elif encoding == "bytearray":
        raw = bytearray(payload.encode())
    redis, commands = redis_transport
    commands.return_value = raw

    assert _lookup(sessionmaker(), redis).find_live(TOKEN_HASH) == _cached(account_id, token_id)


def test_token_cache_accepts_legacy_entries_without_client_id(
    redis_transport: tuple[RedisClientWrapper, MagicMock],
) -> None:
    token_id = str(uuid4())
    payload = _entry(None, token_id)
    del payload["client_id"]
    redis, commands = redis_transport
    commands.return_value = json.dumps(payload)

    assert _lookup(sessionmaker(), redis).find_live(TOKEN_HASH) == _cached(None, token_id, client_id=None)


@pytest.mark.parametrize("raw", ["invalid", b"invalid", bytearray(b"invalid")])
def test_token_cache_negative_entry_is_answered_without_the_database(
    redis_transport: tuple[RedisClientWrapper, MagicMock], raw: str | bytes | bytearray
) -> None:
    redis, commands = redis_transport
    commands.return_value = raw

    # An unbound session maker: reading the database would raise.
    assert _lookup(sessionmaker(), redis).find_live(TOKEN_HASH) is None
    assert _commands_sent(commands) == ["GET"]


@pytest.mark.parametrize(
    "raw",
    [None, "not json", "null", "[]", "42", '"text"', "{}", b"\xff"],
)
def test_token_cache_treats_a_miss_or_malformed_payload_as_a_miss(
    sqlite_session_factory: sessionmaker[Session],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
    raw: str | bytes | None,
) -> None:
    redis, commands = redis_transport
    commands.return_value = raw

    assert _lookup(sqlite_session_factory, redis).find_live(TOKEN_HASH) is None
    commands.assert_called_with("SETEX", KEY, NEGATIVE_TTL_SECONDS, "invalid")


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
        ("expires_at", PAST.isoformat()),
        ("grant_id", "8f9c2f5e-0000-4000-8000-000000000000"),
    ],
)
def test_token_cache_treats_invalid_fields_as_miss(
    sqlite_session_factory: sessionmaker[Session],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
    field: str,
    value: str | int | list[None] | dict[str, None] | None,
) -> None:
    """An invalid field, or an expiry that has passed, in serialized cache data is treated as a cache miss."""
    redis, commands = redis_transport
    commands.return_value = json.dumps({**_entry(None, str(uuid4())), field: value})

    assert _lookup(sqlite_session_factory, redis).find_live(TOKEN_HASH) is None
    commands.assert_called_with("SETEX", KEY, NEGATIVE_TTL_SECONDS, "invalid")


def test_token_lookup_recovers_from_malformed_cache(
    sqlite_session_factory: sessionmaker[Session], redis_transport: tuple[RedisClientWrapper, MagicMock]
) -> None:
    expires_at = datetime.now(UTC) + timedelta(hours=1)
    token_id = _seed(sqlite_session_factory, expires_at=expires_at)
    redis, commands = redis_transport
    commands.return_value = "[]"

    found = _lookup(sqlite_session_factory, redis).find_live(TOKEN_HASH)

    assert found is not None
    assert (found.token_id, found.prefix, found.grant) == (token_id, TokenType.OAUTH_ACCOUNT.prefix, None)
    entry = {
        "subject_email": "who@example.com",
        "subject_issuer": "dify:account",
        "account_id": found.account_id,
        "client_id": "client",
        "token_id": token_id,
        "expires_at": expires_at.isoformat(),
        "grant_id": None,
    }
    commands.assert_called_with("SETEX", KEY, POSITIVE_TTL_SECONDS, json.dumps(entry))


def test_an_expired_row_is_revoked_and_cached_as_invalid(
    sqlite_session_factory: sessionmaker[Session], redis_transport: tuple[RedisClientWrapper, MagicMock]
) -> None:
    token_id = _seed(sqlite_session_factory, expires_at=datetime.now(UTC) - timedelta(seconds=1))
    redis, commands = redis_transport

    assert _lookup(sqlite_session_factory, redis).find_live(TOKEN_HASH) is None

    with sqlite_session_factory() as session:
        row = session.get(OAuthAccessToken, token_id)
        assert row is not None
        assert (row.revoked_at is not None, row.token_hash) == (True, None)
    commands.assert_called_with("SETEX", KEY, NEGATIVE_TTL_SECONDS, "invalid")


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
    redis_transport: tuple[RedisClientWrapper, MagicMock],
    ended: dict[str, datetime],
) -> None:
    grant = OAuthGrant(
        tenant_id=None, account_id="", resource="/openapi/v1/mcp", kind="oauth", name="Claude", scope="openapi:read"
    )
    for field, value in ended.items():
        setattr(grant, field, value)
    _seed(sqlite_session_factory, expires_at=datetime.now(UTC) + timedelta(hours=1), grant=grant)
    redis, commands = redis_transport

    assert _lookup(sqlite_session_factory, redis).find_live(TOKEN_HASH) is None
    assert _commands_sent(commands) == ["GET"]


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
