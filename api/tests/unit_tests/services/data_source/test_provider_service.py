from collections.abc import Callable, Iterator
from unittest.mock import patch

import pytest
from sqlalchemy import Engine, event
from sqlalchemy.orm import Session, sessionmaker

from core.entities.provider_entities import ProviderConfig
from core.plugin.entities.plugin_daemon import (
    PluginDatasourceProviderEntity,
    PluginOAuthCredentialsResponse,
)
from models.base import TypeBase
from models.oauth import DatasourceOauthParamConfig, DatasourceOauthTenantParamConfig, DatasourceProvider
from repositories.data_source.credential_repository import SQLAlchemyDatasourceCredentialRepository
from services.credentials.query import DatasourceCredentialListItem
from services.data_source.credential_gateway import NotionCredentialUnavailableError, RefreshedDatasourceCredential
from services.data_source.provider_service import DatasourceProviderService
from services.plugin.dispatch_identity import PluginOAuthClientConfig
from tests.helpers.unit.credential_query_fakes import DatasourceCredentialLookup, DatasourceCredentialQuery
from tests.helpers.unit.credential_refresh import build_datasource_provider_service

_PLUGIN_IDENTIFIER = f"org/plug:1.0.0@{'a' * 32}"


def make_provider(
    *,
    credential_id: str = "cred-id",
    tenant_id: str = "t1",
    name: str = "name",
    provider: str = "prov",
    plugin_id: str = "org/plug",
    auth_type: str = "api_key",
    encrypted_credentials: dict[str, object] | None = None,
    is_default: bool = False,
    expires_at: int = -1,
) -> DatasourceProvider:
    datasource_provider = DatasourceProvider(
        tenant_id=tenant_id,
        name=name,
        provider=provider,
        plugin_id=plugin_id,
        auth_type=auth_type,
        encrypted_credentials=encrypted_credentials or {},
        is_default=is_default,
        expires_at=expires_at,
    )
    datasource_provider.id = credential_id
    return datasource_provider


def persist(session: Session, *models: TypeBase) -> None:
    session.add_all(models)
    session.commit()


class TestDatasourceProviderService:
    """Runtime credential resolution and refresh for pipeline callers."""

    @pytest.fixture
    def service(self, sqlite_session: Session) -> DatasourceProviderService:
        return build_datasource_provider_service(
            credentials=SQLAlchemyDatasourceCredentialRepository(
                session_factory=sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False)
            )
        )

    @pytest.fixture
    def sqlite_session(self, sqlite_engine: Engine) -> Iterator[Session]:
        """Provide the service with an isolated SQLite-backed session and engine."""
        tables = [
            TypeBase.metadata.tables[model.__tablename__]
            for model in (DatasourceOauthParamConfig, DatasourceOauthTenantParamConfig, DatasourceProvider)
        ]
        TypeBase.metadata.create_all(sqlite_engine, tables=tables)
        session_factory = sessionmaker(bind=sqlite_engine, expire_on_commit=False)
        with session_factory() as session:
            yield session

    @pytest.fixture(autouse=True)
    def patch_externals(self, config_overrides: Callable[..., None]) -> Iterator[None]:
        config_overrides(CONSOLE_API_URL="http://localhost")
        with (
            patch("core.plugin.impl.datasource.PluginDatasourceManager.fetch_datasource_provider") as fetch_provider,
            patch("services.data_source.credential_adapters.encrypter") as mock_enc,
            patch("core.plugin.impl.oauth.OAuthHandler") as mock_oauth,
        ):
            mock_enc.encrypt_token.return_value = "enc_tok"
            mock_enc.decrypt_token.return_value = "dec_tok"
            mock_enc.decrypt.return_value = {"k": "dec"}
            mock_enc.encrypt.return_value = {"k": "enc"}
            mock_enc.obfuscated_token.return_value = "obf"
            mock_enc.mask_plugin_credentials.return_value = {"k": "mask"}

            mock_oauth.return_value.refresh_credentials.return_value = PluginOAuthCredentialsResponse(
                credentials={"k": "v"}, expires_at=9999
            )

            fetch_provider.return_value = PluginDatasourceProviderEntity.model_validate(
                {
                    "provider": "prov",
                    "plugin_unique_identifier": _PLUGIN_IDENTIFIER,
                    "plugin_id": "org/plug",
                    "declaration": {
                        "identity": {
                            "author": "a",
                            "name": "n",
                            "description": {"en_US": "d"},
                            "icon": "i",
                            "label": {"en_US": "l"},
                        },
                        "credentials_schema": [],
                        "oauth_schema": {"credentials_schema": [], "client_schema": []},
                        "provider_type": "local_file",
                        "datasources": [],
                    },
                }
            )

            # Store handles for assertions
            self._enc = mock_enc
            self._oauth = mock_oauth
            yield

    def test_should_return_empty_dict_when_credential_not_found(
        self, service: DatasourceProviderService, sqlite_session: Session
    ) -> None:
        assert service.get_datasource_credentials("t1", "prov", "org/plug") == {}

    def test_stored_notion_id_only_uses_the_bound_credential(
        self, service: DatasourceProviderService, sqlite_session: Session, config_overrides: Callable[..., None]
    ) -> None:
        config_overrides(NOTION_INTEGRATION_TOKEN="integration")
        persist(
            sqlite_session,
            make_provider(
                provider="notion_datasource",
                plugin_id="langgenius/notion_datasource",
                encrypted_credentials={"integration_secret": "team"},
                is_default=True,
            ),
        )
        assert service.get_stored_notion_access_token(tenant_id="t1", credential_id="cred-id") == "team"
        assert service.get_stored_notion_access_token(tenant_id="t1", credential_id=None) == "integration"
        with pytest.raises(NotionCredentialUnavailableError):
            service.get_stored_notion_access_token(tenant_id="t1", credential_id="")

    def test_pipeline_lists_shared_credentials_with_masked_secrets(self, service: DatasourceProviderService) -> None:
        provider = service.provider_manager.fetch_datasource_provider(tenant_id="t1", provider_id="org/plug/prov")
        provider.declaration.credentials_schema = [
            ProviderConfig.model_validate({"name": "key", "type": "secret-input", "label": {"en_US": "Key"}})
        ]
        query = DatasourceCredentialQuery(
            credentials=(
                DatasourceCredentialListItem("cred-id", "team", "api_key", {"key": "cipher"}, None, True, True),
            )
        )
        [credential] = service.list_datasource_credentials("t1", "prov", "org/plug", credential_query=query)
        assert credential["credential"] == {"key": "obf"}
        assert credential["can_set_default"]
        assert query.lookups == [DatasourceCredentialLookup("t1", "prov", "org/plug", None)]

    @pytest.mark.parametrize(
        "oauth_client",
        [
            PluginOAuthClientConfig(_PLUGIN_IDENTIFIER, {}),
            PluginOAuthClientConfig(_PLUGIN_IDENTIFIER, {"oc": "v"}),
        ],
    )
    def test_should_refresh_oauth_tokens_when_expired(
        self,
        service: DatasourceProviderService,
        sqlite_session: Session,
        oauth_client: PluginOAuthClientConfig,
    ) -> None:
        """Expired OAuth credential (expires_at near zero) triggers a refresh."""
        p = make_provider(auth_type="oauth2", expires_at=0, encrypted_credentials={"tok": "x"})
        persist(sqlite_session, p)
        with (
            patch(
                "services.data_source.credential_adapters.PluginDatasourceOAuthClientResolver.resolve",
                return_value=oauth_client,
            ),
            patch.object(service._codec, "decrypt", return_value={"tok": "plain"}),
        ):
            service.get_datasource_credentials("t1", "prov", "org/plug")
        sqlite_session.expire_all()
        assert sqlite_session.get_one(DatasourceProvider, p.id).expires_at == 9999
        refresh = self._oauth.return_value.refresh_credentials
        refresh.assert_called_once()
        assert refresh.call_args.kwargs["user_id"] == "uid-1"
        assert refresh.call_args.kwargs["system_credentials"] == (
            dict(oauth_client.credentials) if oauth_client is not None else {}
        )
        assert refresh.call_args.kwargs["plugin_unique_identifier"] == _PLUGIN_IDENTIFIER

    @pytest.mark.parametrize("refreshed", [{}, {"token": None}, {"token": ["secret"]}, {"token": {"nested": "secret"}}])
    def test_invalid_refresh_preserves_stored_grant(
        self,
        service: DatasourceProviderService,
        sqlite_session: Session,
        monkeypatch: pytest.MonkeyPatch,
        refreshed: dict[str, object],
    ) -> None:
        original: dict[str, object] = {"token": "ciphertext", "refresh_token": "old-refresh"}
        row = make_provider(auth_type="oauth2", expires_at=1, encrypted_credentials=original)
        persist(sqlite_session, row)
        declaration = service.provider_manager.fetch_datasource_provider(tenant_id="t1", provider_id="org/plug/prov")
        assert declaration.declaration.oauth_schema is not None
        declaration.declaration.oauth_schema.credentials_schema = [
            ProviderConfig.model_validate({"type": "secret-input", "name": "token", "required": True})
        ]
        monkeypatch.setattr(
            "services.data_source.credential_adapters.PluginDatasourceOAuthClientResolver.resolve",
            lambda _self, **_: PluginOAuthClientConfig(_PLUGIN_IDENTIFIER, {}),
        )
        self._oauth.return_value.refresh_credentials.return_value = PluginOAuthCredentialsResponse(
            credentials=refreshed, expires_at=9999
        )

        with pytest.raises(ValueError, match="Failed to refresh datasource credentials"):
            service.get_datasource_credentials("t1", "prov", "org/plug")

        sqlite_session.refresh(row)
        assert (row.encrypted_credentials, row.expires_at) == (original, 1)

    def test_refresh_persists_valid_token_and_optional_null_secret(
        self, service: DatasourceProviderService, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        row = make_provider(auth_type="oauth2", expires_at=1, encrypted_credentials={"token": "old"})
        persist(sqlite_session, row)
        declaration = service.provider_manager.fetch_datasource_provider(tenant_id="t1", provider_id="org/plug/prov")
        assert declaration.declaration.oauth_schema is not None
        declaration.declaration.oauth_schema.credentials_schema = [
            ProviderConfig.model_validate({"type": "secret-input", "name": "token", "required": True}),
            ProviderConfig.model_validate({"type": "secret-input", "name": "optional", "required": False}),
        ]
        monkeypatch.setattr(
            "services.data_source.credential_adapters.PluginDatasourceOAuthClientResolver.resolve",
            lambda _self, **_: PluginOAuthClientConfig(_PLUGIN_IDENTIFIER, {}),
        )
        refreshed = {"token": "new", "optional": None}
        self._oauth.return_value.refresh_credentials.return_value = PluginOAuthCredentialsResponse(
            credentials=refreshed, expires_at=9999
        )
        assert service.get_datasource_credentials("t1", "prov", "org/plug") == refreshed
        sqlite_session.refresh(row)
        assert (row.encrypted_credentials, row.expires_at) == ({"token": "enc_tok", "optional": None}, 9999)

    def test_should_include_provider_name_when_refresh_fails(
        self, service: DatasourceProviderService, sqlite_session: Session
    ) -> None:
        p = make_provider(
            name="Credential",
            auth_type="oauth2",
            expires_at=0,
            encrypted_credentials={"tok": "x"},
        )
        persist(sqlite_session, p)
        with (
            patch(
                "services.data_source.credential_adapters.PluginDatasourceOAuthClientResolver.resolve",
                return_value=PluginOAuthClientConfig("org/plug:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", {"oc": "v"}),
            ),
            patch.object(service._codec, "decrypt", return_value={"tok": "plain"}),
        ):
            self._oauth.return_value.refresh_credentials.side_effect = RuntimeError("token endpoint failed")
            with pytest.raises(ValueError, match="provider prov"):
                service.get_datasource_credentials("t1", "prov", "org/plug")

    def test_should_return_decrypted_credentials_when_api_key_not_expired(
        self, service: DatasourceProviderService, sqlite_session: Session
    ) -> None:
        """API key credentials with expires_at=-1 skip refresh and return directly."""
        p = make_provider(encrypted_credentials={"k": "v"})
        persist(sqlite_session, p)
        with (
            patch.object(service._codec, "decrypt", return_value={"k": "plain"}),
        ):
            result = service.get_datasource_credentials("t1", "prov", "org/plug")
        assert result == {"k": "plain"}

    def test_should_fetch_by_credential_id_when_provided(
        self, service: DatasourceProviderService, sqlite_session: Session
    ) -> None:
        """When credential_id is passed, the credential_id filter path (line 113) is taken."""
        p = make_provider(credential_id="cred-id")
        persist(sqlite_session, p)
        with (
            patch.object(service._codec, "decrypt", return_value={"k": "v"}),
        ):
            result = service.get_datasource_credentials("t1", "prov", "org/plug", credential_id="cred-id")
        assert result == {"k": "v"}

    @pytest.mark.parametrize("concurrent_update", [False, True])
    def test_refresh_closes_read_session_and_preserves_concurrent_credentials(
        self,
        service: DatasourceProviderService,
        sqlite_session: Session,
        monkeypatch: pytest.MonkeyPatch,
        concurrent_update: bool,
    ) -> None:
        import time

        from sqlalchemy import update

        row = make_provider(auth_type="oauth2", expires_at=0, encrypted_credentials={"token": "old"})
        persist(sqlite_session, row)
        opened: list[Session] = []

        class ObservedSession(Session):
            pass

        @event.listens_for(ObservedSession, "after_begin")
        def record_session(session: Session, _transaction: object, _connection: object) -> None:
            opened.append(session)

        def refresh(**_kwargs: object) -> RefreshedDatasourceCredential:
            assert opened
            assert all(not session.in_transaction() for session in opened)
            if concurrent_update:
                with Session(sqlite_session.get_bind()) as session, session.begin():
                    session.execute(
                        update(DatasourceProvider)
                        .where(DatasourceProvider.id == row.id)
                        .values(encrypted_credentials={"token": "concurrent"}, expires_at=int(time.time()) + 3600)
                    )
            return RefreshedDatasourceCredential({"token": "refreshed"}, int(time.time()) + 3600)

        service = build_datasource_provider_service(
            credentials=SQLAlchemyDatasourceCredentialRepository(
                session_factory=sessionmaker(bind=sqlite_session.get_bind(), class_=ObservedSession)
            )
        )
        monkeypatch.setattr(service._refresher, "refresh", refresh)
        monkeypatch.setattr(
            service._codec,
            "decrypt",
            lambda record: dict(record.encrypted_credentials),
        )
        result = service.get_datasource_credentials("t1", "prov", "org/plug")
        assert result == {"token": "concurrent" if concurrent_update else "refreshed"}
        assert all(not session.in_transaction() for session in opened)

    def test_selected_credential_must_belong_to_the_requested_provider(
        self, service: DatasourceProviderService, sqlite_session: Session
    ) -> None:
        persist(sqlite_session, make_provider(provider="other-provider", plugin_id="other-plugin"))
        assert service.get_datasource_credentials("t1", "prov", "org/plug", credential_id="cred-id") == {}
