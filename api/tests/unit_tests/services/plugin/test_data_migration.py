"""Tests for services.plugin.data_migration.PluginDataMigration."""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from models.dataset import Dataset
from models.provider_ids import ModelProviderID
from services.plugin.data_migration import PluginDataMigration


def test_migrate_db_records_updates_legacy_provider_names(
    sqlite_engine: Engine,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    unbound_session_factory: sessionmaker[Session],
) -> None:
    assert unbound_session_factory is not sqlite_session_factory
    table_name = "plugin_data_migration_providers"
    with sqlite_engine.begin() as connection:
        connection.execute(
            sa.text(
                f"""
                CREATE TABLE {table_name} (
                    id TEXT PRIMARY KEY,
                    provider_name TEXT
                )
                """
            )
        )
        connection.execute(
            sa.text(f"INSERT INTO {table_name} (id, provider_name) VALUES (:id, :provider_name)"),
            [
                {"id": "00000000-0000-0000-0000-000000000001", "provider_name": "openai"},
                {"id": "00000000-0000-0000-0000-000000000002", "provider_name": "google"},
                {"id": "00000000-0000-0000-0000-000000000003", "provider_name": "langgenius/anthropic/anthropic"},
                {"id": "00000000-0000-0000-0000-000000000004", "provider_name": ""},
            ],
        )

    PluginDataMigration.migrate_db_records(
        table_name, "provider_name", ModelProviderID, session_factory=sqlite_session_factory
    )

    rows = sqlite_session.execute(sa.text(f"SELECT id, provider_name FROM {table_name} ORDER BY id")).all()
    assert rows == [
        ("00000000-0000-0000-0000-000000000001", "langgenius/openai/openai"),
        ("00000000-0000-0000-0000-000000000002", "langgenius/gemini/google"),
        ("00000000-0000-0000-0000-000000000003", "langgenius/anthropic/anthropic"),
        ("00000000-0000-0000-0000-000000000004", ""),
    ]


def test_migrate_datasets_updates_legacy_embedding_providers(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    unbound_session_factory: sessionmaker[Session],
) -> None:
    assert unbound_session_factory is not sqlite_session_factory
    sqlite_session.add_all(
        [
            Dataset(
                id="00000000-0000-0000-0000-000000000011",
                tenant_id="00000000-0000-0000-0000-000000000001",
                name="Legacy provider",
                created_by="account-1",
                embedding_model_provider="openai",
            ),
            Dataset(
                id="00000000-0000-0000-0000-000000000012",
                tenant_id="00000000-0000-0000-0000-000000000001",
                name="Canonical provider",
                created_by="account-1",
                embedding_model_provider="langgenius/anthropic/anthropic",
            ),
            Dataset(
                id="00000000-0000-0000-0000-000000000013",
                tenant_id="00000000-0000-0000-0000-000000000001",
                name="Empty provider",
                created_by="account-1",
                embedding_model_provider="",
            ),
        ]
    )
    sqlite_session.commit()

    PluginDataMigration.migrate_datasets(session_factory=sqlite_session_factory)

    sqlite_session.expire_all()
    providers = {
        dataset.id: dataset.embedding_model_provider
        for dataset in sqlite_session.scalars(
            sa.select(Dataset).where(
                Dataset.id.in_(
                    [
                        "00000000-0000-0000-0000-000000000011",
                        "00000000-0000-0000-0000-000000000012",
                        "00000000-0000-0000-0000-000000000013",
                    ]
                )
            )
        )
    }
    assert providers == {
        "00000000-0000-0000-0000-000000000011": "langgenius/openai/openai",
        "00000000-0000-0000-0000-000000000012": "langgenius/anthropic/anthropic",
        "00000000-0000-0000-0000-000000000013": "",
    }
