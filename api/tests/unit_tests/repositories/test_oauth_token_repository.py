"""The token lookup and the ``auth:token:{hash}`` entry it shares with the enterprise Go server."""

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
from repositories.oauth_token_repository import (
    NEGATIVE_TTL_SECONDS,
    POSITIVE_TTL_SECONDS,
    TOKEN_CACHE_KEY_FMT,
    SQLAlchemyOAuthTokenLookup,
)
from services.authorization_server.contracts import StoredToken

TOKEN_HASH = "token-hash"
KEY = TOKEN_CACHE_KEY_FMT.format(hash=TOKEN_HASH)
# Far ahead: a cached entry past its expiry is read from the database.
EXPIRES_AT = datetime(2099, 1, 1, tzinfo=UTC)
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


def _lookup(session_maker: sessionmaker[Session], redis: RedisClientWrapper) -> SQLAlchemyOAuthTokenLookup:
    return SQLAlchemyOAuthTokenLookup(session_maker=session_maker, redis_client=redis)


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
