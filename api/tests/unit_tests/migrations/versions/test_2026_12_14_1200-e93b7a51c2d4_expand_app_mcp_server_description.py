import importlib.util
import io
from pathlib import Path
from types import ModuleType

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory

from models.model import AppMCPServer

API = Path(__file__).resolve().parents[4]
MIGRATION = API / "migrations/versions/2026_12_14_1200-e93b7a51c2d4_expand_app_mcp_server_description.py"


def migration() -> ModuleType:
    """Load the actual description migration without application initialization."""
    spec = importlib.util.spec_from_file_location("mcp_description_migration", MIGRATION)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_revision_extends_the_upstream_head() -> None:
    revision = migration()
    assert revision.down_revision == "b7e4c9a21f58"
    assert ScriptDirectory(str(API / "migrations")).get_heads() == [revision.revision]
    assert isinstance(AppMCPServer.__table__.c.description.type, sa.Text)
    assert not AppMCPServer.__table__.c.description.nullable


@pytest.mark.parametrize("dialect", ["postgresql", "mysql"])
@pytest.mark.parametrize("direction", ["upgrade", "downgrade"])
def test_migration_renders_portable_ddl(dialect: str, direction: str) -> None:
    output = io.StringIO()
    context = MigrationContext.configure(dialect_name=dialect, opts={"as_sql": True, "output_buffer": output})
    with Operations.context(context):
        if direction == "upgrade":
            migration().upgrade()
        else:
            migration().downgrade()
    ddl = output.getvalue()
    assert "ALTER TABLE app_mcp_servers" in ddl
    assert "description" in ddl
    assert ("TEXT" if direction == "upgrade" else "VARCHAR(255)") in ddl
    if dialect == "mysql":
        assert "NOT NULL" in ddl


def test_upgrade_preserves_data_and_downgrade_restores_type() -> None:
    engine = sa.create_engine("sqlite://")
    table = sa.Table(
        "app_mcp_servers",
        sa.MetaData(),
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("description", sa.String(255), nullable=False),
    )
    table.metadata.create_all(engine)
    original = "工单总结助手"
    with engine.begin() as connection:
        connection.execute(table.insert().values(id="server", description=original))
        context = MigrationContext.configure(connection)
        with Operations.context(context):
            migration().upgrade()
        column = next(item for item in sa.inspect(connection).get_columns(table.name) if item["name"] == "description")
        assert isinstance(column["type"], sa.Text)
        assert not column["nullable"]
        assert connection.scalar(sa.select(table.c.description)) == original
        long_description = "中" * 1024
        connection.execute(table.update().values(description=long_description))
        assert connection.scalar(sa.select(table.c.description)) == long_description
        connection.execute(table.update().values(description=original))
        with Operations.context(context):
            migration().downgrade()
        column = next(item for item in sa.inspect(connection).get_columns(table.name) if item["name"] == "description")
        assert isinstance(column["type"], sa.String)
        assert column["type"].length == 255
        assert not column["nullable"]
        assert connection.scalar(sa.select(table.c.description)) == original
    engine.dispose()
