"""Check the Agent role repair against the published schema and both SQL dialects."""

from io import StringIO
from pathlib import Path
from types import ModuleType

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory

_MIGRATIONS = Path(__file__).resolve().parents[4] / "migrations"
_REVISION = "af522fcc36e1"


@pytest.fixture(scope="module")
def migration() -> ModuleType:
    """Load the actual upgrade and downgrade operations from the revision graph."""
    script = ScriptDirectory(str(_MIGRATIONS)).get_revision(_REVISION)
    assert script is not None
    return script.module


def test_role_repair_is_on_the_single_head_chain(migration: ModuleType) -> None:
    """Keep the published parent and allow subsequent revisions to extend the chain."""
    scripts = ScriptDirectory(str(_MIGRATIONS))
    [head] = scripts.get_heads()
    assert migration.down_revision == "2c85aed4013a"
    assert _REVISION in {script.revision for script in scripts.iterate_revisions(head, "base")}


@pytest.mark.parametrize("dialect", ["postgresql", "mysql"])
def test_widen_short_role_only(migration: ModuleType, dialect: str) -> None:
    """Render the online DDL for a narrow column and check reruns and downgrade are harmless."""
    output = StringIO()
    context = MigrationContext.configure(dialect_name=dialect, opts={"as_sql": True, "output_buffer": output})
    with Operations.context(context):
        migration._widen_role({"type": sa.VARCHAR(64), "nullable": True, "default": None})
        ddl = output.getvalue().strip()
        if dialect == "postgresql":
            assert ddl == "ALTER TABLE agents ALTER COLUMN role TYPE VARCHAR(255);"
        else:
            assert ddl == "ALTER TABLE agents MODIFY `role` VARCHAR(255) NULL;"
        for length in (255, 512, None):
            migration._widen_role({"type": sa.VARCHAR(length), "nullable": False, "default": None})
        migration.downgrade()
        assert output.getvalue().strip() == ddl


@pytest.mark.parametrize("dialect", ["postgresql", "mysql"])
def test_offline_script_guards_width_at_execution(migration: ModuleType, dialect: str) -> None:
    """Offline scripts must not narrow an already wider column or undo the repair."""
    output = StringIO()
    context = MigrationContext.configure(dialect_name=dialect, opts={"as_sql": True, "output_buffer": output})
    with Operations.context(context):
        migration.upgrade()
        upgrade_sql = output.getvalue()
        migration.downgrade()
    assert output.getvalue() == upgrade_sql
    assert "character_maximum_length < 255" in upgrade_sql
    if dialect == "postgresql":
        assert "ALTER TABLE agents ALTER COLUMN role TYPE VARCHAR(255);" in upgrade_sql
        assert "NOT NULL" not in upgrade_sql
        assert "DEFAULT" not in upgrade_sql
    else:
        assert "ALTER TABLE agents MODIFY COLUMN `role` VARCHAR(255)" in upgrade_sql
        assert "IS_NULLABLE" in upgrade_sql
        assert "COLUMN_DEFAULT" in upgrade_sql
