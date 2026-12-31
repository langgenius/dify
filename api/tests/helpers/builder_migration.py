"""Load the single Builder revision for focused migration and schema tests."""

import importlib.util
from pathlib import Path
from types import ModuleType

from alembic.script import ScriptDirectory

BUILDER_REVISION = "430a56d97885"
BUILDER_MAIN_REVISION = "f8b6e2c4a901"
KNOWLEDGE_AGENT_REVISION = "6b1d2f4e8a90"
BUILDER_MERGE_REVISION = "998595ace7d2"
END_USER_AUTH_REVISION = "6ef794ace1e2"
END_USER_AUTH_MERGE_REVISION = "7a813c6b9df0"
EXTERNAL_AGENT_REVISION = "c3025byoa1124"
FILE_TRANSFER_REVISION = "3d9a6f1c2b84"
FINAL_MERGE_REVISION = "3cf8b601ae72"
AGENT_DIFYCTL_PAT_REVISION = "b7e4c9a21f58"
WORKSPACE_LIMITS_FILE_TRANSFER_MERGE_REVISION = "e16ca0b15f79"
WORKSPACE_LIMITS_BUILDER_MERGE_REVISION = "492caf561b66"
WORKSPACE_LIMITS_DIFYCTL_MERGE_REVISION = "f9c2a6104db8"
MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"
BUILDER_MIGRATION_PATH = MIGRATIONS_DIR / "versions" / "2026_11_23_1100-430a56d97885_add_dify_builder_schema.py"


def resolve_single_head_after_final_merge(scripts: ScriptDirectory) -> tuple[str, list[str]]:
    """Return the single head and the revisions still pending from the final Builder merge.

    Enforces two invariants:
    1. The Alembic migration graph has exactly one head.
    2. ``FINAL_MERGE_REVISION`` is an ancestor of that single head.
    """
    heads = scripts.get_heads()
    assert len(heads) == 1, f"Expected a single Alembic head, got {heads}"
    head_revision = heads[0]

    ancestors = {revision.revision for revision in scripts.iterate_revisions(head_revision, "base")}
    assert FINAL_MERGE_REVISION in ancestors, (
        f"Single head {head_revision} is not a descendant of {FINAL_MERGE_REVISION}"
    )
    remaining = scripts.iterate_revisions(head_revision, FINAL_MERGE_REVISION, implicit_base=True)
    return head_revision, [revision.revision for revision in reversed(list(remaining))]


def load_builder_migration() -> ModuleType:
    """Return a fresh revision module without executing any database operations."""
    spec = importlib.util.spec_from_file_location("builder_schema_migration", BUILDER_MIGRATION_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
