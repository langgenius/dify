from sqlalchemy.orm import Session, sessionmaker

from models.provider import Provider
from models.tools import BuiltinToolProvider
from services.plugin.plugin_migration import PluginMigration

TENANT_ID = "11111111-1111-1111-1111-111111111111"
OTHER_TENANT_ID = "22222222-2222-2222-2222-222222222222"
USER_ID = "33333333-3333-3333-3333-333333333333"


def test_extract_installed_plugin_ids_collects_models_and_tools_of_the_tenant(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    unbound_session_factory: sessionmaker[Session],
) -> None:
    assert unbound_session_factory is not sqlite_session_factory
    sqlite_session.add_all(
        [
            Provider(tenant_id=TENANT_ID, provider_name="openai"),
            Provider(tenant_id=TENANT_ID, provider_name="langgenius/google/google"),
            Provider(tenant_id=OTHER_TENANT_ID, provider_name="anthropic"),
            BuiltinToolProvider(
                name="Jina",
                tenant_id=TENANT_ID,
                user_id=USER_ID,
                provider="jina",
                encrypted_credentials="ciphertext",
            ),
            BuiltinToolProvider(
                name="Other tenant",
                tenant_id=OTHER_TENANT_ID,
                user_id=USER_ID,
                provider="google",
                encrypted_credentials="ciphertext",
            ),
        ]
    )
    sqlite_session.commit()

    plugin_ids = set(PluginMigration.extract_installed_plugin_ids(TENANT_ID, session_maker=sqlite_session_factory))

    assert plugin_ids == {"langgenius/openai", "langgenius/gemini", "langgenius/jina_tool"}


def test_extract_installed_plugin_ids_returns_empty_for_a_tenant_without_rows(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    unbound_session_factory: sessionmaker[Session],
) -> None:
    assert unbound_session_factory is not sqlite_session_factory
    sqlite_session.add(Provider(tenant_id=TENANT_ID, provider_name="openai"))
    sqlite_session.commit()

    assert (
        list(PluginMigration.extract_installed_plugin_ids(OTHER_TENANT_ID, session_maker=sqlite_session_factory)) == []
    )
