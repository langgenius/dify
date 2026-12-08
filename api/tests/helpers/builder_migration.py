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
MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"
BUILDER_MIGRATION_PATH = MIGRATIONS_DIR / "versions" / "2026_11_23_1100-430a56d97885_add_dify_builder_schema.py"


def resolve_single_head_after_final_merge(scripts: ScriptDirectory) -> tuple[str, list[str]]:
    """Return ``(head_revision, linear_post_merge_revisions)`` in upgrade order.

    Enforces two invariants:
    1. The Alembic migration graph has exactly one head.
    2. Every revision appended after ``FINAL_MERGE_REVISION`` forms a single
       unbranched linear chain (no forks or additional merge nodes) leading back
       to ``FINAL_MERGE_REVISION``.
    """
    heads = scripts.get_heads()
    assert len(heads) == 1, f"Expected a single Alembic head, got {heads}"
    head_revision = heads[0]

    post_merge_desc: list[str] = []
    current = scripts.get_revision(head_revision)
    while current is not None and current.revision != FINAL_MERGE_REVISION:
        assert isinstance(current.down_revision, str), (
            f"Revision {current.revision} after {FINAL_MERGE_REVISION} must have a single linear parent, "
            f"got {current.down_revision!r}"
        )
        post_merge_desc.append(current.revision)
        current = scripts.get_revision(current.down_revision)

    assert current is not None, f"Single head {head_revision} is not a linear descendant of {FINAL_MERGE_REVISION}"
    assert current.revision == FINAL_MERGE_REVISION, (
        f"Single head {head_revision} is not a linear descendant of {FINAL_MERGE_REVISION}"
    )
    post_merge_desc.reverse()
    return head_revision, post_merge_desc


def load_builder_migration() -> ModuleType:
    """Return a fresh revision module without executing any database operations."""
    spec = importlib.util.spec_from_file_location("builder_schema_migration", BUILDER_MIGRATION_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
