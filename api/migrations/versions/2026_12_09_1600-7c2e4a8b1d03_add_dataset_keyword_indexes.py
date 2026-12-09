"""add dataset_keyword_indexes table for row-based economy keyword index

Revision ID: 7c2e4a8b1d03
Revises: 6b1d2f4e8a90
Create Date: 2026-12-09 16:00:00.000000

Replaces single-JSON-blob keyword index reads and rewrites with normalized
(dataset_id, keyword, node_id) rows while keeping dataset_keyword_tables
intact for backward compatibility and lazy backfill.
"""

import sqlalchemy as sa
from alembic import op

import models

revision = "7c2e4a8b1d03"
down_revision = "3cf8b601ae72"
branch_labels = None
depends_on = None


def _id_kwargs() -> dict:
    kwargs: dict = {"nullable": False}
    if op.get_bind().dialect.name == "postgresql":
        kwargs["server_default"] = sa.text("uuidv7()")
    return kwargs


def upgrade() -> None:
    op.create_table(
        "dataset_keyword_indexes",
        sa.Column("id", models.types.StringUUID(), **_id_kwargs()),
        sa.Column("dataset_id", models.types.StringUUID(), nullable=False),
        sa.Column("keyword", sa.String(length=255), nullable=False),
        sa.Column("node_id", models.types.StringUUID(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="dataset_keyword_index_pkey"),
        sa.UniqueConstraint("dataset_id", "keyword", "node_id", name="dataset_keyword_index_unique_idx"),
    )
    op.create_index(
        "dataset_keyword_index_dataset_keyword_idx",
        "dataset_keyword_indexes",
        ["dataset_id", "keyword"],
        unique=False,
    )
    op.create_index(
        "dataset_keyword_index_dataset_node_idx",
        "dataset_keyword_indexes",
        ["dataset_id", "node_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("dataset_keyword_index_dataset_node_idx", table_name="dataset_keyword_indexes")
    op.drop_index("dataset_keyword_index_dataset_keyword_idx", table_name="dataset_keyword_indexes")
    op.drop_table("dataset_keyword_indexes")
