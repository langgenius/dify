"""Exercise both schemas deployed under the same knowledge access revision."""

from collections.abc import Iterator
from io import StringIO
from pathlib import Path
from types import ModuleType

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory

_COMPATIBILITY = "e61ac91216ab"


def _migration(revision_id: str) -> ModuleType:
    """Load an existing revision and check the deployment upgrade boundary."""
    revision = ScriptDirectory(str(Path(__file__).resolve().parents[3] / "migrations")).get_revision(revision_id)
    assert revision is not None
    if revision_id == _COMPATIBILITY:
        assert revision.down_revision == "d3151c1216"
    return revision.module


@pytest.fixture
def connection() -> Iterator[sa.Connection]:
    engine = sa.create_engine("sqlite://")
    try:
        with engine.begin() as bind, Operations.context(MigrationContext.configure(bind)):
            bind.exec_driver_sql("CREATE TABLE accounts (id CHAR(36) PRIMARY KEY)")
            bind.exec_driver_sql("CREATE TABLE agents (id CHAR(36) PRIMARY KEY)")
            bind.exec_driver_sql("CREATE TABLE oauth_access_tokens (id CHAR(36) PRIMARY KEY)")
            bind.exec_driver_sql("INSERT INTO accounts VALUES ('member')")
            bind.exec_driver_sql("INSERT INTO agents VALUES ('agent')")
            yield bind
    finally:
        engine.dispose()


@pytest.fixture
def deployed_connection(connection: sa.Connection) -> sa.Connection:
    """The original deployment stored an implicit resource and referenced the old grant table."""
    sql = connection.exec_driver_sql
    sql("CREATE TABLE knowledge_agent_clients (id CHAR(36) PRIMARY KEY, name VARCHAR(255) NOT NULL)")
    sql(
        "CREATE TABLE knowledge_agent_grants (id CHAR(36) PRIMARY KEY, tenant_id CHAR(36) NOT NULL, "
        "account_id CHAR(36) NOT NULL REFERENCES accounts(id) ON DELETE CASCADE, "
        "scope VARCHAR(64) NOT NULL, client_ref CHAR(36))"
    )
    sql("CREATE INDEX knowledge_agent_grant_account_idx ON knowledge_agent_grants (account_id, tenant_id)")
    sql("CREATE INDEX knowledge_agent_grant_tenant_idx ON knowledge_agent_grants (tenant_id)")
    sql(
        "CREATE TABLE knowledge_agent_grant_spaces (grant_id CHAR(36) NOT NULL "
        "REFERENCES knowledge_agent_grants(id) ON DELETE CASCADE, control_space_id CHAR(36) NOT NULL, "
        "tenant_id CHAR(36) NOT NULL, PRIMARY KEY (grant_id, control_space_id))"
    )
    sql(
        "CREATE TABLE knowledge_agent_refresh_tokens (id CHAR(36) PRIMARY KEY, grant_id CHAR(36) NOT NULL "
        "REFERENCES knowledge_agent_grants(id) ON DELETE CASCADE, token_hash VARCHAR(64) NOT NULL UNIQUE)"
    )
    sql("CREATE INDEX knowledge_agent_refresh_token_grant_idx ON knowledge_agent_refresh_tokens (grant_id)")
    sql("ALTER TABLE oauth_access_tokens ADD COLUMN knowledge_agent_grant_id CHAR(36)")
    sql("CREATE INDEX idx_oauth_knowledge_agent_grant ON oauth_access_tokens (knowledge_agent_grant_id)")
    sql("INSERT INTO knowledge_agent_clients VALUES ('client', 'Reader')")
    sql("INSERT INTO knowledge_agent_grants VALUES ('grant', 'tenant', 'member', 'knowledge:read', 'client')")
    sql("INSERT INTO knowledge_agent_grant_spaces VALUES ('grant', 'space', 'tenant')")
    sql("INSERT INTO knowledge_agent_refresh_tokens VALUES ('refresh', 'grant', 'digest')")
    sql("INSERT INTO oauth_access_tokens VALUES ('access', 'grant'), ('unrelated', NULL)")

    return connection


def test_deployed_knowledge_connections_keep_their_tokens_and_spaces(deployed_connection: sa.Connection) -> None:
    sql = deployed_connection.exec_driver_sql
    _migration(_COMPATIBILITY).upgrade()
    _migration(_COMPATIBILITY).upgrade()

    inspector = sa.inspect(deployed_connection)
    assert set(inspector.get_table_names()).isdisjoint(
        {"knowledge_agent_clients", "knowledge_agent_grants", "knowledge_agent_refresh_tokens"}
    )
    assert "knowledge_agent_grant_id" not in {c["name"] for c in inspector.get_columns("oauth_access_tokens")}
    columns = {c["name"]: c for c in inspector.get_columns("oauth_grants")}
    assert columns["resource"]["nullable"] is False
    scope = columns["scope"]["type"]
    assert isinstance(scope, sa.String)
    assert scope.length == 255
    assert {
        index["name"]: index["column_names"]
        for table in ("oauth_grants", "oauth_refresh_tokens", "oauth_access_tokens")
        for index in inspector.get_indexes(table)
    } == {
        "oauth_grant_account_idx": ["account_id", "tenant_id"],
        "oauth_grant_tenant_idx": ["tenant_id"],
        "oauth_refresh_token_grant_idx": ["grant_id"],
        "idx_oauth_access_tokens_grant": ["grant_id"],
    }
    assert sql(
        "SELECT g.id, g.tenant_id, g.account_id, g.resource, g.scope, c.name, s.control_space_id, r.token_hash, a.id "
        "FROM oauth_grants g JOIN oauth_clients c ON g.client_ref = c.id "
        "JOIN knowledge_agent_grant_spaces s ON s.grant_id = g.id "
        "JOIN oauth_refresh_tokens r ON r.grant_id = g.id JOIN oauth_access_tokens a ON a.grant_id = g.id"
    ).one() == ("grant", "tenant", "member", "/mcp/knowledge", "knowledge:read", "Reader", "space", "digest", "access")
    assert sql("SELECT grant_id FROM oauth_access_tokens WHERE id = 'unrelated'").scalar_one() is None
    for table in ("knowledge_agent_grant_spaces", "oauth_refresh_tokens"):
        [foreign_key] = inspector.get_foreign_keys(table)
        assert foreign_key["referred_table"] == "oauth_grants"
    assert sql("PRAGMA foreign_key_check").all() == []
    assert sql("SELECT id, difyctl_pat_id, difyctl_pat_encrypted FROM agents").one() == ("agent", None, None)


def test_current_schema_preserves_other_resources_and_existing_agent_credentials(connection: sa.Connection) -> None:
    """An installation that already ran both upstream revisions must not have its data rewritten."""
    sql = connection.exec_driver_sql
    sql("CREATE TABLE knowledge_fs_external_access_policies (id CHAR(36) PRIMARY KEY)")
    _migration("6b1d2f4e8a90").upgrade()
    _migration("b7e4c9a21f58").upgrade()
    sql("UPDATE agents SET difyctl_pat_id = 'token', difyctl_pat_encrypted = 'ciphertext'")
    sql(
        "INSERT INTO oauth_grants (id, tenant_id, account_id, resource, kind, name, scope) "
        "VALUES ('other', 'tenant', 'member', '/mcp/other', 'personal', 'Token', 'other:read')"
    )
    sql("INSERT INTO oauth_access_tokens (id, grant_id) VALUES ('access', 'other')")

    _migration(_COMPATIBILITY).upgrade()
    _migration(_COMPATIBILITY).upgrade()

    assert sql("SELECT resource, scope FROM oauth_grants WHERE id = 'other'").one() == ("/mcp/other", "other:read")
    assert sql("SELECT grant_id FROM oauth_access_tokens WHERE id = 'access'").scalar_one() == "other"
    assert sql("SELECT difyctl_pat_id, difyctl_pat_encrypted FROM agents").one() == ("token", "ciphertext")


def test_conflicting_tables_abort_before_any_schema_change(deployed_connection: sa.Connection) -> None:
    sql = deployed_connection.exec_driver_sql
    sql("CREATE TABLE oauth_refresh_tokens (id CHAR(36) PRIMARY KEY)")
    sql("INSERT INTO oauth_refresh_tokens VALUES ('other')")
    schema = "SELECT name, sql FROM sqlite_master ORDER BY name"
    before = sql(schema).all()

    with pytest.raises(RuntimeError):
        _migration(_COMPATIBILITY).upgrade()

    assert sql(schema).all() == before
    assert sql("SELECT id FROM oauth_refresh_tokens").scalar_one() == "other"
    assert sql("SELECT id FROM knowledge_agent_refresh_tokens").scalar_one() == "refresh"


def test_retry_after_partial_ddl_preserves_existing_values(deployed_connection: sa.Connection) -> None:
    """A retry fills only missing PAT columns and grants left without a resource."""
    sql = deployed_connection.exec_driver_sql
    sql("ALTER TABLE agents ADD COLUMN difyctl_pat_id CHAR(36)")
    sql("UPDATE agents SET difyctl_pat_id = 'existing'")
    sql("ALTER TABLE knowledge_agent_grants RENAME TO oauth_grants")
    sql("ALTER TABLE oauth_grants ADD COLUMN resource VARCHAR(255)")
    sql(
        "INSERT INTO oauth_grants (id, tenant_id, account_id, scope, resource) "
        "VALUES ('other', 'tenant', 'member', 'other:read', '/mcp/other')"
    )

    _migration(_COMPATIBILITY).upgrade()

    assert sql("SELECT difyctl_pat_id, difyctl_pat_encrypted FROM agents").one() == ("existing", None)
    assert sql("SELECT id, resource FROM oauth_grants ORDER BY id").all() == [
        ("grant", "/mcp/knowledge"),
        ("other", "/mcp/other"),
    ]
    assert sql("PRAGMA foreign_key_check").all() == []


@pytest.mark.parametrize("dialect", ["postgresql", "mysql"])
def test_legacy_upgrade_compiles_for_supported_databases(deployed_connection: sa.Connection, dialect: str) -> None:
    """Compile DDL from a legacy schema snapshot without contacting a database server."""
    output = StringIO()
    context = MigrationContext.configure(
        dialect_name=dialect, opts={"as_sql": True, "literal_binds": True, "output_buffer": output}
    )
    migration = _migration(_COMPATIBILITY)
    with Operations.context(context):
        migration.upgrade()
        migration.downgrade()
        assert not output.getvalue()
        migration._reconcile(sa.inspect(deployed_connection))

    ddl = output.getvalue()
    assert "RENAME TO oauth_grants" in ddl
    assert "UPDATE oauth_grants SET resource='/mcp/knowledge' WHERE oauth_grants.resource IS NULL" in ddl
    if dialect == "postgresql":
        assert "ADD COLUMN difyctl_pat_id UUID" in ddl
        assert "RENAME knowledge_agent_grant_id TO grant_id" in ddl
        assert "ALTER INDEX idx_oauth_knowledge_agent_grant RENAME TO idx_oauth_access_tokens_grant" in ddl
        assert "ALTER COLUMN resource SET NOT NULL" in ddl
    else:
        assert "ADD COLUMN difyctl_pat_id CHAR(36)" in ddl
        assert "CHANGE knowledge_agent_grant_id grant_id CHAR(36)" in ddl
        assert "RENAME INDEX idx_oauth_knowledge_agent_grant TO idx_oauth_access_tokens_grant" in ddl
        assert "MODIFY resource VARCHAR(255) NOT NULL" in ddl
