from sqlalchemy.orm import Session, sessionmaker

from core.plugin.entities.plugin_daemon import PluginDatasourceProviderEntity
from enums.credentials import PermissionEnum
from models.oauth import DatasourceProvider
from repositories.data_source.credential_repository import SQLAlchemyDatasourceCredentialRepository
from services.rag_pipeline.rag_pipeline_manage_service import RagPipelineManageService


def _provider(plugin: str, *, oauth: bool = False, api_key: bool = False) -> PluginDatasourceProviderEntity:
    return PluginDatasourceProviderEntity.model_validate(
        {
            "plugin_id": plugin,
            "provider": "source",
            "plugin_unique_identifier": f"{plugin}:1",
            "declaration": {
                "provider_type": "online_document",
                "identity": {
                    "name": "source",
                    "author": "team",
                    "label": {"en_US": "Source"},
                    "description": {"en_US": "Documents"},
                    "icon": "icon",
                },
                "credentials_schema": [{"name": "key", "type": "secret-input"}] if api_key else [],
                "oauth_schema": {"client_schema": [], "credentials_schema": []} if oauth else None,
            },
        }
    )


def test_catalog_reports_actor_visible_grants_without_selecting_a_default(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    grants: list[tuple[str, PermissionEnum, dict[str, str], str]] = [
        ("org/personal", PermissionEnum.ONLY_ME, {"token": "private"}, "workspace"),
        ("org/team", PermissionEnum.ALL_TEAM, {"key": "team"}, "workspace"),
        ("org/empty", PermissionEnum.ALL_TEAM, {}, "workspace"),
        ("org/elsewhere", PermissionEnum.ALL_TEAM, {"token": "other tenant"}, "elsewhere"),
    ]
    with sqlite_session_factory.begin() as session:
        for plugin, visibility, grant, workspace in grants:
            session.add(
                DatasourceProvider(
                    tenant_id=workspace,
                    user_id="owner",
                    provider="source",
                    plugin_id=plugin,
                    name="credential",
                    auth_type="oauth2" if plugin != "org/team" else "api-key",
                    encrypted_credentials=grant,
                    visibility=visibility,
                    expires_at=1,
                )
            )

    def installed(workspace: str) -> list[PluginDatasourceProviderEntity]:
        assert workspace == "workspace"
        return [
            _provider("org/personal", oauth=True),
            _provider("org/team", api_key=True),
            _provider("org/local"),
            _provider("org/empty", oauth=True),
            _provider("org/elsewhere", oauth=True),
        ]

    store = SQLAlchemyDatasourceCredentialRepository(session_factory=sqlite_session_factory)
    catalog = RagPipelineManageService(installed, store.authorized_provider_keys)
    for member in ("owner", "another"):
        result = catalog.list_rag_pipeline_datasources("workspace", member)
        assert {provider.plugin_id for provider in result if provider.is_authorized} == (
            {"org/team", "org/local", "org/personal"} if member == "owner" else {"org/team", "org/local"}
        )
    assert (
        store.get_provider_credential(
            workspace_id="workspace", plugin_id="org/personal", provider="source", credential_id=None
        )
        is None
    )
