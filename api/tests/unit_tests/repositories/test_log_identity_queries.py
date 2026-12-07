"""Verify app-scoped account lookups in shared log identity search."""

from sqlalchemy import literal, select
from sqlalchemy.dialects import postgresql

from models.account import Account
from repositories.log_identity_queries import _account_search_statement


def test_account_search_materializes_scoped_account_ids_on_postgresql() -> None:
    """Materialize app-scoped account IDs first so PostgreSQL probes accounts by PK."""
    visible_account_ids = select(literal("account-1").label("account_id")).distinct()
    statement = _account_search_statement(
        visible_account_ids=visible_account_ids,
        account_match=Account.name.ilike("%alice%", escape="\\"),
    )

    compiled = str(statement.compile(dialect=postgresql.dialect()))

    assert "WITH visible_log_accounts AS MATERIALIZED" in compiled
    assert "JOIN visible_log_accounts ON accounts.id = visible_log_accounts." in compiled
    assert "EXISTS" not in compiled
