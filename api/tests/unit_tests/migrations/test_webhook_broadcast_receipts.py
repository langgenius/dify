"""The webhook schema migration upgrades/downgrades and compiles for both supported databases."""

from importlib import import_module
from io import StringIO

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations


def test_webhook_migration_round_trip() -> None:
    migration = import_module("migrations.versions.4b7f19d2c830_webhook_broadcast_receipts")
    engine = sa.create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(sa.text("CREATE TABLE workflow_webhook_triggers (id VARCHAR(36) PRIMARY KEY)"))
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
            assert set(sa.inspect(connection).get_table_names()) == {
                "workflow_webhook_triggers",
                "webhook_receipts",
                "webhook_deliveries",
            }
            assert {column["name"] for column in sa.inspect(connection).get_columns("workflow_webhook_triggers")} == {
                "id",
                "published_node_config",
                "published_workflow_id",
            }
            receipt_columns = {column["name"] for column in sa.inspect(connection).get_columns("webhook_receipts")}
            assert "node_id" in receipt_columns
            receipt_indexes = {
                index["name"]: index["column_names"] for index in sa.inspect(connection).get_indexes("webhook_receipts")
            }
            assert receipt_indexes["webhook_receipt_created_idx"] == ["created_at", "id"]
            assert receipt_indexes["webhook_receipt_owner_node_idx"] == ["tenant_id", "app_id", "node_id", "id"]
            migration.downgrade()
        assert sa.inspect(connection).get_table_names() == ["workflow_webhook_triggers"]
        assert [column["name"] for column in sa.inspect(connection).get_columns("workflow_webhook_triggers")] == ["id"]
    engine.dispose()


@pytest.mark.parametrize("dialect", ["postgresql", "mysql"])
def test_webhook_migration_compiles_without_dialect_specific_columns(dialect: str) -> None:
    migration = import_module("migrations.versions.4b7f19d2c830_webhook_broadcast_receipts")
    output = StringIO()
    context = MigrationContext.configure(dialect_name=dialect, opts={"as_sql": True, "output_buffer": output})
    with Operations.context(context):
        migration.upgrade()
        migration.downgrade()
    ddl = output.getvalue()
    assert "CREATE TABLE webhook_receipts" in ddl
    assert "CREATE TABLE webhook_deliveries" in ddl
    assert "webhook_delivery_recovery_idx" in ddl
    assert "DROP TABLE webhook_receipts" in ddl
