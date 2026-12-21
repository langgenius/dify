from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial

import pytest
from sqlalchemy import Engine, Index, select, update
from sqlalchemy.orm import Session, sessionmaker

from constants.oauth_bearer import TOKEN_CACHE_KEY_FMT
from extensions.ext_redis import RedisClientWrapper
from libs.oauth_bearer import sha256_hex
from models.oauth import OAuthAccessToken
from repositories.oauth_device_token_repository import SQLAlchemyOAuthDeviceTokenRepository
from services.entities.account_entities import AccountSnapshot
from services.oauth_device_adapters import OAuthDeviceTokenIssuanceGateway


@dataclass
class _RawRedis:
    deleted: list[str | bytes] = field(default_factory=list)

    def delete(self, *names: str | bytes) -> None:
        self.deleted.extend(names)


@dataclass
class _TTLPolicy:
    days: int = 14
    workspace_ids: list[str | None] = field(default_factory=list)

    def ttl_days(self, workspace_id: str | None) -> int:
        self.workspace_ids.append(workspace_id)
        return self.days


def _account(account_id: str = "account-1", email: str = "ada@example.com") -> AccountSnapshot:
    now = datetime.now(UTC)
    return AccountSnapshot(
        id=account_id,
        name="Ada",
        email=email,
        avatar=None,
        is_password_set=True,
        interface_language="en-US",
        interface_theme="light",
        timezone="UTC",
        last_login_at=now,
        last_login_ip="127.0.0.1",
        status="active",
        initialized_at=now,
        created_at=now,
    )


def _repository(
    sqlite_session_factory: sessionmaker[Session],
) -> tuple[
    OAuthDeviceTokenIssuanceGateway,
    SQLAlchemyOAuthDeviceTokenRepository,
    _RawRedis,
    _TTLPolicy,
]:
    raw_redis = _RawRedis()
    redis = RedisClientWrapper()
    redis.initialize(raw_redis)  # type: ignore[arg-type]
    ttl_policy = _TTLPolicy()
    repository = SQLAlchemyOAuthDeviceTokenRepository(session_factory=sqlite_session_factory, redis=redis)
    return (
        OAuthDeviceTokenIssuanceGateway(tokens=repository, ttl_policy=ttl_policy),
        repository,
        raw_redis,
        ttl_policy,
    )


def test_issue_account_token_persists_with_short_lived_session(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    issuer, _repository_, _redis, ttl_policy = _repository(sqlite_session_factory)

    issued = issuer.issue_account_token(
        account=_account(),
        workspace_id="workspace-1",
        client_id="difyctl",
        device_label="Laptop",
    )

    assert issued.token.startswith("dfoa_")
    assert ttl_policy.workspace_ids == ["workspace-1"]
    sqlite_session.expire_all()
    record = sqlite_session.get(OAuthAccessToken, issued.token_id)
    assert record is not None
    assert record.account_id == "account-1"
    assert record.subject_issuer == "dify:account"
    assert record.token_hash == sha256_hex(issued.token)


def test_issue_reuses_the_device_row_under_a_new_id_and_invalidates_old_cache(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    issuer, _repository_, redis, _ttl_policy = _repository(sqlite_session_factory)
    issue_token = partial(
        issuer.issue_account_token,
        account=_account(),
        workspace_id="workspace-1",
        client_id="difyctl",
        device_label="Laptop",
    )

    first = issue_token()
    second = issue_token()

    sqlite_session.expire_all()
    records = list(sqlite_session.scalars(select(OAuthAccessToken)).all())
    assert [(record.id, record.token_hash, record.revoked_at) for record in records] == [
        (second.token_id, sha256_hex(second.token), None)
    ]
    assert second.token_id != first.token_id
    assert redis.deleted == [TOKEN_CACHE_KEY_FMT.format(hash=sha256_hex(first.token))]


def _add_mysql_device_index(engine: Engine) -> None:
    # MySQL builds uq_oauth_active_per_device without its WHERE revoked_at IS NULL.
    Index(
        "uq_oauth_active_per_device",
        OAuthAccessToken.subject_email,
        OAuthAccessToken.subject_issuer,
        OAuthAccessToken.client_id,
        OAuthAccessToken.device_label,
        unique=True,
    ).create(engine)


# spec: openapi-auth/relogin-replaces-the-previous-credential-of-the-device
def test_relogin_after_logout_succeeds_under_the_mysql_index(
    sqlite_engine: Engine,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _add_mysql_device_index(sqlite_engine)
    issuer, repository, _redis, _ttl_policy = _repository(sqlite_session_factory)
    issue_token = partial(
        issuer.issue_account_token,
        account=_account(),
        workspace_id="workspace-1",
        client_id="difyctl",
        device_label="Laptop",
    )

    first = issue_token()
    second = issue_token()
    assert repository.revoke_account_session(account_id="account-1", token_id=second.token_id) is True
    third = issue_token()

    sqlite_session.expire_all()
    records = list(sqlite_session.scalars(select(OAuthAccessToken)).all())
    assert [(record.id, record.revoked_at) for record in records] == [(third.token_id, None)]
    assert len({first.token_id, second.token_id, third.token_id}) == 3


def test_external_relogin_counts_as_a_new_login_under_the_mysql_index(
    sqlite_engine: Engine,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _add_mysql_device_index(sqlite_engine)
    issuer, _repository_, _redis, _ttl_policy = _repository(sqlite_session_factory)
    issue_token = partial(
        issuer.issue_external_token,
        subject_email="external@example.com",
        subject_issuer="https://idp.example.com",
        client_id="difyctl",
        device_label="Laptop",
    )
    first = issue_token()
    before_sso_change = datetime(2026, 1, 1)
    sqlite_session.execute(update(OAuthAccessToken).values(created_at=before_sso_change))
    sqlite_session.commit()

    second = issue_token()

    sqlite_session.expire_all()
    [record] = sqlite_session.scalars(select(OAuthAccessToken)).all()
    assert record.id == second.token_id != first.token_id
    assert record.created_at.replace(tzinfo=None) > before_sso_change


def test_rotation_leaves_an_authorization_server_grant_row_alone(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    grant_row = OAuthAccessToken(
        subject_email="ada@example.com",
        subject_issuer="dify:account",
        account_id="account-1",
        client_id="difyctl",
        device_label="Laptop",
        prefix="dfoa_",
        token_hash=sha256_hex("grant-token"),
        expires_at=datetime(2099, 1, 1, tzinfo=UTC),
        revoked_at=datetime(2026, 1, 1, tzinfo=UTC),
        grant_id="grant-1",
    )
    sqlite_session.add(grant_row)
    sqlite_session.commit()
    issuer, _repository_, _redis, _ttl_policy = _repository(sqlite_session_factory)

    issued = issuer.issue_account_token(
        account=_account(), workspace_id="workspace-1", client_id="difyctl", device_label="Laptop"
    )

    sqlite_session.expire_all()
    kept = sqlite_session.get(OAuthAccessToken, grant_row.id)
    assert kept is not None
    assert kept.token_hash == sha256_hex("grant-token")
    assert issued.token_id != grant_row.id


def test_rollback_rotation_removes_new_token_and_restores_previous_session(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    issuer, _repository_, redis, _ttl_policy = _repository(sqlite_session_factory)
    issue_token = partial(
        issuer.issue_account_token,
        account=_account(),
        workspace_id="workspace-1",
        client_id="difyctl",
        device_label="Laptop",
    )
    first = issue_token()
    second = issue_token()

    assert issuer.rollback_token(second) is True

    sqlite_session.expire_all()
    first_record = sqlite_session.get(OAuthAccessToken, first.token_id)
    assert first_record is not None
    assert first_record.revoked_at is None
    assert first_record.token_hash == sha256_hex(first.token)
    assert sqlite_session.get(OAuthAccessToken, second.token_id) is None
    assert redis.deleted == [
        TOKEN_CACHE_KEY_FMT.format(hash=sha256_hex(first.token)),
        TOKEN_CACHE_KEY_FMT.format(hash=sha256_hex(second.token)),
        TOKEN_CACHE_KEY_FMT.format(hash=sha256_hex(first.token)),
    ]


def test_rollback_does_not_restore_predecessor_after_later_rotation(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    issuer, _repository_, _redis, _ttl_policy = _repository(sqlite_session_factory)
    issue_token = partial(
        issuer.issue_account_token,
        account=_account(),
        workspace_id="workspace-1",
        client_id="difyctl",
        device_label="Laptop",
    )
    first = issue_token()
    second = issue_token()
    third = issue_token()

    assert issuer.rollback_token(second) is False

    sqlite_session.expire_all()
    records = list(sqlite_session.scalars(select(OAuthAccessToken)).all())
    assert [(record.id, record.revoked_at) for record in records] == [(third.token_id, None)]
    assert first.token_id != third.token_id


def test_list_account_sessions_pages_only_live_owned_tokens(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    issuer, repository, _redis, _ttl_policy = _repository(sqlite_session_factory)
    account = _account()
    for device_label in ("Laptop", "Desktop"):
        issuer.issue_account_token(
            account=account,
            workspace_id="workspace-1",
            client_id="difyctl",
            device_label=device_label,
        )
    issuer.issue_account_token(
        account=_account("account-2", "grace@example.com"),
        workspace_id="workspace-2",
        client_id="difyctl",
        device_label="Other",
    )

    page = repository.list_account_sessions(account_id="account-1", page=1, limit=1)

    assert page.total == 2
    assert len(page.items) == 1
    assert page.items[0].device_label in {"Laptop", "Desktop"}


def test_revoke_account_session_scopes_update_and_invalidates_cache(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    issuer, repository, redis, _ttl_policy = _repository(sqlite_session_factory)
    issued = issuer.issue_account_token(
        account=_account(),
        workspace_id="workspace-1",
        client_id="difyctl",
        device_label="Laptop",
    )

    assert repository.revoke_account_session(account_id="account-2", token_id=issued.token_id) is False
    assert repository.revoke_account_session(account_id="account-1", token_id=issued.token_id) is True

    sqlite_session.expire_all()
    record = sqlite_session.get(OAuthAccessToken, issued.token_id)
    assert record is not None
    assert record.revoked_at is not None
    assert record.token_hash is None
    assert redis.deleted == [TOKEN_CACHE_KEY_FMT.format(hash=sha256_hex(issued.token))]


def test_issue_external_token_rejects_empty_issuer(sqlite_session_factory: sessionmaker[Session]) -> None:
    issuer, _repository_, _redis, _ttl_policy = _repository(sqlite_session_factory)

    with pytest.raises(ValueError, match="non-empty subject_issuer"):
        issuer.issue_external_token(
            subject_email="external@example.com",
            subject_issuer=" ",
            client_id="difyctl",
            device_label="CLI",
        )
