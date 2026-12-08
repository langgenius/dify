import json
import logging
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from sqlalchemy import exists, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from constants.end_user_connections import OAuthClientSource
from core.helper.name_generator import generate_incremental_name
from core.helper.position_helper import is_filtered
from core.helper.provider_cache import NoOpProviderCredentialCache, ToolProviderCredentialsCache
from core.plugin.entities.plugin_daemon import CredentialType
from core.plugin.plugin_service import PluginService
from core.tools.builtin_tool.provider import BuiltinToolProviderController
from core.tools.builtin_tool.providers._positions import BuiltinToolProviderSort
from core.tools.entities.api_entities import (
    ToolApiEntity,
    ToolProviderApiEntity,
    ToolProviderCredentialApiEntity,
    ToolProviderCredentialInfoApiEntity,
)
from core.tools.errors import ToolProviderNotFoundError
from core.tools.plugin_tool.provider import PluginToolProviderController
from core.tools.tool_label_manager import ToolLabelManager
from core.tools.tool_manager import ToolManager
from core.tools.utils.encryption import ProviderConfigCache, create_provider_encrypter
from core.tools.utils.system_encryption import decrypt_system_params
from extensions.ext_database import db
from extensions.ext_redis import redis_client
from models.account import Account
from models.enums import PermissionEnum
from models.provider_ids import ToolProviderID
from models.tools import BuiltinToolProvider, ToolOAuthSystemClient, ToolOAuthTenantClient
from repositories.end_user_connection_repository import EndUserConnectionRepository
from services.credentials.query import CredentialQuery, ToolCredentialRecord
from services.credentials.secret_credentials import (
    CredentialSecretUpdateError,
    SecretUpdates,
    describe_secrets,
    merge_credentials,
)
from services.plugin.dispatch_identity import PluginOAuthClientConfig
from services.tools.tools_transform_service import ToolTransformService

logger = logging.getLogger(__name__)


class BuiltinToolManageService:
    __MAX_BUILTIN_TOOL_PROVIDER_COUNT__ = 100

    @staticmethod
    def delete_custom_oauth_client_params(tenant_id: str, provider: str):
        """
        delete custom oauth client params
        """
        tool_provider = ToolProviderID(provider)
        with sessionmaker(bind=db.engine).begin() as session:
            client = session.scalar(
                select(ToolOAuthTenantClient)
                .where(
                    ToolOAuthTenantClient.tenant_id == tenant_id,
                    ToolOAuthTenantClient.provider == tool_provider.provider_name,
                    ToolOAuthTenantClient.plugin_id == tool_provider.plugin_id,
                )
                .with_for_update()
            )
            if client is not None:
                EndUserConnectionRepository.disconnect_oauth_client_connections(
                    session,
                    tenant_id=tenant_id,
                    provider=str(tool_provider),
                    source=OAuthClientSource.WORKSPACE,
                    configuration_id=client.id,
                )
                session.delete(client)
        return {"result": "success"}

    @staticmethod
    def get_builtin_tool_provider_oauth_client_schema(tenant_id: str, provider_name: str):
        """
        get builtin tool provider oauth client schema
        """
        provider = ToolManager.get_builtin_provider(provider_name, tenant_id)
        verified = not isinstance(provider, PluginToolProviderController) or PluginService.is_plugin_verified(
            tenant_id, provider.plugin_unique_identifier
        )

        is_oauth_custom_client_enabled = BuiltinToolManageService.is_oauth_custom_client_enabled(
            tenant_id, provider_name
        )
        is_system_oauth_params_exists = verified and BuiltinToolManageService.is_oauth_system_client_exists(
            provider_name
        )
        schema = provider.get_oauth_client_schema()
        client_params = BuiltinToolManageService._get_decrypted_custom_oauth_client_params(tenant_id, provider_name)
        result = {
            "schema": schema,
            "is_oauth_custom_client_enabled": is_oauth_custom_client_enabled,
            "is_system_oauth_params_exists": is_system_oauth_params_exists,
            "client_params": BuiltinToolManageService._mask_oauth_client_params(
                tenant_id, provider_name, client_params
            ),
            "client_secrets": describe_secrets(schema, client_params),
            "redirect_uri": f"{dify_config.CONSOLE_API_URL}/console/api/oauth/plugin/{provider_name}/tool/callback",
        }
        return result

    @staticmethod
    def list_builtin_tool_provider_tools(tenant_id: str, provider: str) -> list[ToolApiEntity]:
        """
        list builtin tool provider tools

        :param tenant_id: the id of the tenant
        :param provider: the name of the provider

        :return: the list of tools
        """
        provider_controller = ToolManager.get_builtin_provider(provider, tenant_id)
        tools = provider_controller.get_tools()

        result: list[ToolApiEntity] = []
        for tool in tools or []:
            result.append(
                ToolTransformService.convert_tool_entity_to_api_entity(
                    tool=tool,
                    tenant_id=tenant_id,
                    labels=ToolLabelManager.get_tool_labels(provider_controller),
                )
            )

        return result

    @staticmethod
    def get_builtin_tool_provider_info(tenant_id: str, provider: str):
        """
        get builtin tool provider info
        """
        provider_controller = ToolManager.get_builtin_provider(provider, tenant_id)
        # check if user has added the provider
        builtin_provider = BuiltinToolManageService.get_builtin_provider(provider, tenant_id)
        if builtin_provider is None:
            raise ValueError(f"you have not added provider {provider}")

        entity = ToolTransformService.builtin_provider_to_user_provider(
            provider_controller=provider_controller,
            db_provider=builtin_provider,
            decrypt_credentials=True,
        )

        entity.original_credentials = {}
        return entity

    @staticmethod
    def list_builtin_provider_credentials_schema(provider_name: str, credential_type: CredentialType, tenant_id: str):
        """
        list builtin provider credentials schema

        :param credential_type: credential type
        :param provider_name: the name of the provider
        :param tenant_id: the id of the tenant
        :return: the list of tool providers
        """
        provider = ToolManager.get_builtin_provider(provider_name, tenant_id)
        return provider.get_credentials_schema_by_type(credential_type)

    @staticmethod
    def update_builtin_tool_provider(
        user_id: str,
        tenant_id: str,
        provider: str,
        credential_id: str,
        credentials: dict[str, Any] | None = None,
        name: str | None = None,
        secret_updates: SecretUpdates | None = None,
    ):
        """Update a credential's values and/or name.

        Values change only for editable credential types and only when ``credentials``
        or ``secret_updates`` is given; they are merged with the stored values by
        ``merge_credentials``, validated with the provider when allowed, and
        re-encrypted. A ``CredentialSecretUpdateError`` propagates unchanged so the
        transport can report it; other failures become ``ValueError``. On failure
        nothing is persisted.
        """
        cache: ProviderConfigCache | None = None
        with sessionmaker(bind=db.engine).begin() as session:
            # get if the provider exists
            db_provider = session.scalar(
                select(BuiltinToolProvider)
                .where(
                    BuiltinToolProvider.tenant_id == tenant_id,
                    BuiltinToolProvider.id == credential_id,
                )
                .limit(1)
            )
            if db_provider is None:
                raise ValueError(f"you have not added provider {provider}")

            try:
                if CredentialType.of(db_provider.credential_type).is_editable() and (
                    credentials or secret_updates is not None
                ):
                    provider_controller = ToolManager.get_builtin_provider(provider, tenant_id)
                    if not provider_controller.need_credentials:
                        raise ValueError(f"provider {provider} does not need credentials")

                    encrypter, cache = BuiltinToolManageService.create_tool_encrypter(
                        tenant_id, db_provider, provider, provider_controller
                    )

                    new_credentials = merge_credentials(
                        schema=provider_controller.get_credentials_schema_by_type(db_provider.credential_type),
                        stored=encrypter.decrypt(db_provider.credentials),
                        values=credentials or {},
                        secret_updates=secret_updates,
                    )

                    if CredentialType.of(db_provider.credential_type).is_validate_allowed():
                        provider_controller.validate_credentials(user_id, new_credentials)

                    # encrypt credentials
                    db_provider.encrypted_credentials = json.dumps(encrypter.encrypt(new_credentials))

                # update name if provided
                if name and name != db_provider.name:
                    # check if the name is already used
                    if session.scalar(
                        select(
                            exists().where(
                                BuiltinToolProvider.tenant_id == tenant_id,
                                BuiltinToolProvider.provider == provider,
                                BuiltinToolProvider.name == name,
                            )
                        )
                    ):
                        raise ValueError(f"the credential name '{name}' is already used")

                    db_provider.name = name

                # Visibility is immutable after creation — no update path. To change scope,
                # create a new credential. partial-member access is handled by RBAC.

            except CredentialSecretUpdateError:
                raise
            except Exception as e:
                raise ValueError(str(e)) from e
        if cache is not None:
            cache.delete()
        return {"result": "success"}

    @staticmethod
    def add_builtin_tool_provider(
        user_id: str,
        api_type: CredentialType,
        tenant_id: str,
        provider: str,
        credentials: dict[str, Any],
        expires_at: int = -1,
        name: str | None = None,
        visibility: str | None = None,
        secret_updates: SecretUpdates | None = None,
    ):
        """Create a credential for the provider and return its ID.

        With ``secret_updates``, ``credentials`` holds only non-secret fields and the
        secrets come from ``secret_updates``; both are checked by ``merge_credentials``
        against the schema of ``api_type``. A ``CredentialSecretUpdateError`` propagates
        unchanged; other failures become ``ValueError``. Nothing is persisted on failure.
        """
        try:
            provider_controller = ToolManager.get_builtin_provider(provider, tenant_id)
            if not provider_controller.need_credentials:
                raise ValueError(f"provider {provider} does not need credentials")

            if secret_updates is not None:
                credentials = merge_credentials(
                    schema=provider_controller.get_credentials_schema_by_type(api_type),
                    stored={},
                    values=credentials,
                    secret_updates=secret_updates,
                )

            # Validation may call external services, so it runs before the lock is taken
            # to keep its duration independent of the lock timeout.
            if CredentialType.of(api_type).is_validate_allowed():
                provider_controller.validate_credentials(user_id, credentials)

            lock = f"builtin_tool_provider_create_lock:{tenant_id}_{provider}"
            # The transaction commits before the lock is released, so concurrent requests
            # see this credential when they check the count limit and the name.
            with redis_client.lock(lock, timeout=20):
                with sessionmaker(bind=db.engine).begin() as session:
                    provider_count = (
                        session.scalar(
                            select(func.count(BuiltinToolProvider.id)).where(
                                BuiltinToolProvider.tenant_id == tenant_id,
                                BuiltinToolProvider.provider == provider,
                            )
                        )
                        or 0
                    )

                    # check if the provider count is reached the limit
                    if provider_count >= BuiltinToolManageService.__MAX_BUILTIN_TOOL_PROVIDER_COUNT__:
                        raise ValueError(f"you have reached the maximum number of providers for {provider}")

                    # generate name if not provided
                    if name is None or name == "":
                        name = BuiltinToolManageService.generate_builtin_tool_provider_name(
                            session=session, tenant_id=tenant_id, provider=provider, credential_type=api_type
                        )
                    else:
                        # check if the name is already used
                        if session.scalar(
                            select(
                                exists().where(
                                    BuiltinToolProvider.tenant_id == tenant_id,
                                    BuiltinToolProvider.provider == provider,
                                    BuiltinToolProvider.name == name,
                                )
                            )
                        ):
                            raise ValueError(f"the credential name '{name}' is already used")

                    # create encrypter
                    encrypter, _ = create_provider_encrypter(
                        tenant_id=tenant_id,
                        config=[
                            x.to_basic_provider_config()
                            for x in provider_controller.get_credentials_schema_by_type(api_type)
                        ],
                        cache=NoOpProviderCredentialCache(),
                    )

                    visibility_enum = PermissionEnum(visibility) if visibility else PermissionEnum.ALL_TEAM
                    # Plugin credentials only expose only_me / all_team_members at creation;
                    # partial-member access is handled by workspace RBAC, not per-credential.
                    if visibility_enum == PermissionEnum.PARTIAL_TEAM:
                        raise ValueError("partial_members visibility is no longer supported for plugin credentials")

                    db_provider = BuiltinToolProvider(
                        tenant_id=tenant_id,
                        user_id=user_id,
                        provider=provider,
                        encrypted_credentials=json.dumps(encrypter.encrypt(credentials)),
                        credential_type=api_type,
                        name=name,
                        expires_at=expires_at if expires_at is not None else -1,
                        visibility=visibility_enum,
                    )

                    session.add(db_provider)
                    session.flush()
                    credential_id = db_provider.id
        except CredentialSecretUpdateError:
            raise
        except Exception as e:
            raise ValueError(str(e)) from e

        return {"result": "success", "id": credential_id}

    @staticmethod
    def create_tool_encrypter(
        tenant_id: str,
        db_provider: BuiltinToolProvider | ToolCredentialRecord,
        provider: str,
        provider_controller: BuiltinToolProviderController,
    ):
        encrypter, cache = create_provider_encrypter(
            tenant_id=tenant_id,
            config=[
                x.to_basic_provider_config()
                for x in provider_controller.get_credentials_schema_by_type(db_provider.credential_type)
            ],
            cache=ToolProviderCredentialsCache(tenant_id=tenant_id, provider=provider, credential_id=db_provider.id),
        )
        return encrypter, cache

    @staticmethod
    def generate_builtin_tool_provider_name(
        tenant_id: str, provider: str, credential_type: CredentialType, *, session: Session
    ) -> str:
        db_providers = session.scalars(
            select(BuiltinToolProvider)
            .where(
                BuiltinToolProvider.tenant_id == tenant_id,
                BuiltinToolProvider.provider == provider,
                BuiltinToolProvider.credential_type == credential_type,
            )
            .order_by(BuiltinToolProvider.created_at.desc())
        ).all()
        return generate_incremental_name(
            [provider.name for provider in db_providers],
            f"{credential_type.get_name()}",
        )

    @staticmethod
    def get_builtin_tool_provider_credentials(
        tenant_id: str,
        provider_name: str,
        user: Account | None = None,
        include_credential_ids: list[str] | None = None,
        *,
        credential_query: CredentialQuery,
    ) -> list[ToolProviderCredentialApiEntity]:
        """
        get builtin tool provider credentials, filtered by visibility.

        ``user`` is used to filter the result list by per-credential visibility
        (only_me / all_team_members / legacy partial_members). When ``None`` the
        query returns every credential for the tenant — meant for internal /
        background callers that don't act on behalf of a specific user.

        ``include_credential_ids`` lets callers request specific credential IDs that should be
        returned even if the visibility filter would normally hide them (e.g. an only_me credential
        owned by another member which the current workflow/agent node still references). Those
        rows are marked with ``from_other_member=True`` so the UI can render them as
        borrowed-from-teammate (selectable but not editable).
        """
        providers = credential_query.list_tools(
            workspace_id=tenant_id,
            provider=provider_name,
            actor_id=user.id if user else None,
            include_credential_ids=include_credential_ids or (),
        )
        if not providers:
            return []
        provider_controller = ToolManager.get_builtin_provider(providers[0].provider, tenant_id)
        credentials: list[ToolProviderCredentialApiEntity] = []
        for provider in providers:
            encrypter, _ = BuiltinToolManageService.create_tool_encrypter(
                tenant_id, provider, provider.provider, provider_controller
            )
            decrypted = encrypter.decrypt(provider.credentials)
            credentials.append(
                ToolProviderCredentialApiEntity(
                    id=provider.id,
                    name=provider.name,
                    provider=provider.provider,
                    credential_type=provider.credential_type,
                    is_default=provider.is_default,
                    credentials=dict(encrypter.mask_plugin_credentials(decrypted)),
                    secrets=describe_secrets(
                        provider_controller.get_credentials_schema_by_type(provider.credential_type), decrypted
                    ),
                    visibility=provider.visibility,
                    created_by=provider.created_by,
                    partial_member_list=list(provider.partial_member_ids),
                    from_other_member=provider.from_other_member,
                )
            )
        return credentials

    @staticmethod
    def get_builtin_tool_provider_credential_info(
        tenant_id: str,
        provider: str,
        user: Account | None = None,
        include_credential_ids: list[str] | None = None,
        *,
        credential_query: CredentialQuery,
    ) -> ToolProviderCredentialInfoApiEntity:
        """
        get builtin tool provider credential info
        """
        provider_controller = ToolManager.get_builtin_provider(provider, tenant_id)
        supported_credential_types = provider_controller.get_supported_credential_types()
        credentials = BuiltinToolManageService.get_builtin_tool_provider_credentials(
            tenant_id,
            provider,
            user=user,
            include_credential_ids=include_credential_ids,
            credential_query=credential_query,
        )
        credential_info = ToolProviderCredentialInfoApiEntity(
            supported_credential_types=supported_credential_types,
            is_oauth_custom_client_enabled=BuiltinToolManageService.is_oauth_custom_client_enabled(tenant_id, provider),
            credentials=credentials,
        )

        return credential_info

    @staticmethod
    def delete_builtin_tool_provider(tenant_id: str, provider: str, credential_id: str):
        """
        delete tool provider
        """
        with sessionmaker(bind=db.engine).begin() as session:
            db_provider = session.scalar(
                select(BuiltinToolProvider)
                .where(
                    BuiltinToolProvider.tenant_id == tenant_id,
                    BuiltinToolProvider.id == credential_id,
                )
                .limit(1)
            )

            if db_provider is None:
                raise ValueError(f"you have not added provider {provider}")

            session.delete(db_provider)

            # delete cache
            provider_controller = ToolManager.get_builtin_provider(provider, tenant_id)
            _, cache = BuiltinToolManageService.create_tool_encrypter(
                tenant_id, db_provider, provider, provider_controller
            )
            cache.delete()

        return {"result": "success"}

    @staticmethod
    def set_default_provider(tenant_id: str, provider: str, id: str):
        """
        set default provider
        """
        with sessionmaker(bind=db.engine).begin() as session:
            # get provider
            target_provider = session.scalar(
                select(BuiltinToolProvider)
                .where(BuiltinToolProvider.id == id, BuiltinToolProvider.tenant_id == tenant_id)
                .limit(1)
            )
            if target_provider is None:
                raise ValueError("provider not found")

            # clear default provider (tenant-scoped: only one default per provider per workspace)
            session.execute(
                update(BuiltinToolProvider)
                .where(
                    BuiltinToolProvider.tenant_id == tenant_id,
                    BuiltinToolProvider.provider == provider,
                    BuiltinToolProvider.is_default.is_(True),
                )
                .values(is_default=False)
                .execution_options(synchronize_session=False)
            )

            # set new default provider
            target_provider.is_default = True

        return {"result": "success"}

    @staticmethod
    def is_oauth_system_client_exists(provider_name: str) -> bool:
        """
        check if oauth system client exists
        """
        tool_provider = ToolProviderID(provider_name)
        with Session(db.engine, autoflush=False) as session:
            system_client = session.scalar(
                select(ToolOAuthSystemClient)
                .where(
                    ToolOAuthSystemClient.plugin_id == tool_provider.plugin_id,
                    ToolOAuthSystemClient.provider == tool_provider.provider_name,
                )
                .limit(1)
            )
            return system_client is not None

    @staticmethod
    def is_oauth_custom_client_enabled(tenant_id: str, provider: str) -> bool:
        """
        check if oauth custom client is enabled
        """
        tool_provider = ToolProviderID(provider)
        with Session(db.engine, autoflush=False) as session:
            user_client = session.scalar(
                select(ToolOAuthTenantClient)
                .where(
                    ToolOAuthTenantClient.tenant_id == tenant_id,
                    ToolOAuthTenantClient.provider == tool_provider.provider_name,
                    ToolOAuthTenantClient.plugin_id == tool_provider.plugin_id,
                    ToolOAuthTenantClient.enabled.is_(True),
                )
                .limit(1)
            )
            return user_client is not None and user_client.enabled

    @staticmethod
    def get_oauth_client(
        tenant_id: str, provider: str, *, provider_controller: PluginToolProviderController | None = None
    ) -> PluginOAuthClientConfig | None:
        """
        get builtin tool provider
        """
        tool_provider = ToolProviderID(provider)
        if provider_controller is None:
            provider_controller = ToolManager.get_plugin_provider(provider, tenant_id)
        plugin_unique_identifier = provider_controller.plugin_unique_identifier
        encrypter, _ = create_provider_encrypter(
            tenant_id=tenant_id,
            config=[x.to_basic_provider_config() for x in provider_controller.get_oauth_client_schema()],
            cache=NoOpProviderCredentialCache(),
        )
        with Session(db.engine, autoflush=False) as session:
            user_client = session.scalar(
                select(ToolOAuthTenantClient)
                .where(
                    ToolOAuthTenantClient.tenant_id == tenant_id,
                    ToolOAuthTenantClient.provider == tool_provider.provider_name,
                    ToolOAuthTenantClient.plugin_id == tool_provider.plugin_id,
                    ToolOAuthTenantClient.enabled.is_(True),
                )
                .limit(1)
            )
            oauth_params: Mapping[str, Any] | None = None
            if user_client:
                oauth_params = encrypter.decrypt(user_client.oauth_params)
                return PluginOAuthClientConfig(plugin_unique_identifier, dict(oauth_params))

            # only verified provider can use official oauth client
            is_verified = PluginService.is_plugin_verified(tenant_id, plugin_unique_identifier)
            if not is_verified:
                return None

            system_client = session.scalar(
                select(ToolOAuthSystemClient)
                .where(
                    ToolOAuthSystemClient.plugin_id == tool_provider.plugin_id,
                    ToolOAuthSystemClient.provider == tool_provider.provider_name,
                )
                .limit(1)
            )
            if system_client:
                try:
                    oauth_params = decrypt_system_params(system_client.encrypted_oauth_params)
                except Exception as e:
                    raise ValueError(f"Error decrypting system oauth params: {e}") from e

            return (
                PluginOAuthClientConfig(plugin_unique_identifier, dict(oauth_params))
                if oauth_params is not None
                else None
            )

    @staticmethod
    def get_builtin_tool_provider_icon(provider: str):
        """
        get tool provider icon and it's mimetype
        """
        icon_path, mime_type = ToolManager.get_hardcoded_provider_icon(provider)
        icon_bytes = Path(icon_path).read_bytes()

        return icon_bytes, mime_type

    @staticmethod
    def list_builtin_tools(user_id: str, tenant_id: str) -> list[ToolProviderApiEntity]:
        """
        list builtin tools
        """
        # get all builtin providers
        provider_controllers = ToolManager.list_builtin_providers(tenant_id)

        # get all user added providers
        db_providers: list[BuiltinToolProvider] = ToolManager.list_default_builtin_providers(tenant_id)

        # rewrite db_providers
        for db_provider in db_providers:
            db_provider.provider = str(ToolProviderID(db_provider.provider))

        # find provider
        def find_provider(provider):
            return next(filter(lambda db_provider: db_provider.provider == provider, db_providers), None)

        result: list[ToolProviderApiEntity] = []

        for provider_controller in provider_controllers:
            try:
                # handle include, exclude
                if is_filtered(
                    include_set=dify_config.POSITION_TOOL_INCLUDES_SET,
                    exclude_set=dify_config.POSITION_TOOL_EXCLUDES_SET,
                    data=provider_controller,
                    name_func=lambda x: x.entity.identity.name,
                ):
                    continue

                # convert provider controller to user provider
                user_builtin_provider = ToolTransformService.builtin_provider_to_user_provider(
                    provider_controller=provider_controller,
                    db_provider=find_provider(provider_controller.entity.identity.name),
                    decrypt_credentials=True,
                )

                # add icon
                ToolTransformService.repack_provider(tenant_id=tenant_id, provider=user_builtin_provider)

                tools = provider_controller.get_tools()
                for tool in tools or []:
                    user_builtin_provider.tools.append(
                        ToolTransformService.convert_tool_entity_to_api_entity(
                            tenant_id=tenant_id,
                            tool=tool,
                            labels=ToolLabelManager.get_tool_labels(provider_controller),
                        )
                    )

                result.append(user_builtin_provider)
            except Exception as e:
                raise e

        return BuiltinToolProviderSort.sort(result)

    @staticmethod
    def get_builtin_provider(provider_name: str, tenant_id: str) -> BuiltinToolProvider | None:
        """
        This method is used to fetch the builtin provider from the database
        1.if the default provider exists, return the default provider
        2.if the default provider does not exist, return the oldest provider
        """
        with Session(db.engine, autoflush=False) as session:
            try:
                full_provider_name = provider_name
                provider_id_entity = ToolProviderID(provider_name)
                provider_name = provider_id_entity.provider_name

                if provider_id_entity.organization != "langgenius":
                    provider = session.scalar(
                        select(BuiltinToolProvider)
                        .where(
                            BuiltinToolProvider.tenant_id == tenant_id,
                            BuiltinToolProvider.provider == full_provider_name,
                        )
                        .order_by(
                            BuiltinToolProvider.is_default.desc(),  # default=True first
                            BuiltinToolProvider.created_at.asc(),  # oldest first
                        )
                        .limit(1)
                    )
                else:
                    provider = session.scalar(
                        select(BuiltinToolProvider)
                        .where(
                            BuiltinToolProvider.tenant_id == tenant_id,
                            (BuiltinToolProvider.provider == provider_name)
                            | (BuiltinToolProvider.provider == full_provider_name),
                        )
                        .order_by(
                            BuiltinToolProvider.is_default.desc(),  # default=True first
                            BuiltinToolProvider.created_at.asc(),  # oldest first
                        )
                        .limit(1)
                    )

                if provider is None:
                    return None

                provider.provider = ToolProviderID(provider.provider).to_string()
                return provider
            except Exception:
                # it's an old provider without organization
                return session.scalar(
                    select(BuiltinToolProvider)
                    .where(BuiltinToolProvider.tenant_id == tenant_id, BuiltinToolProvider.provider == provider_name)
                    .order_by(
                        BuiltinToolProvider.is_default.desc(),  # default=True first
                        BuiltinToolProvider.created_at.asc(),  # oldest first
                    )
                    .limit(1)
                )

    @staticmethod
    def save_custom_oauth_client_params(
        tenant_id: str,
        provider: str,
        client_params: dict[str, Any] | None = None,
        enable_oauth_custom_client: bool | None = None,
        secret_updates: SecretUpdates | None = None,
    ):
        """Save the workspace OAuth client parameters and/or its enabled flag.

        ``client_params`` and ``secret_updates`` are merged with the stored parameters
        by ``merge_credentials``; a ``CredentialSecretUpdateError`` aborts the save.
        Changing the parameters or disabling the client disconnects the end-user
        connections that were authorized through it.
        """
        if client_params is None and enable_oauth_custom_client is None and secret_updates is None:
            return {"result": "success"}

        tool_provider = ToolProviderID(provider)
        provider_controller = ToolManager.get_builtin_provider(provider, tenant_id)
        if not provider_controller:
            raise ToolProviderNotFoundError(f"Provider {provider} not found")

        if not isinstance(provider_controller, (BuiltinToolProviderController, PluginToolProviderController)):
            raise ValueError(f"Provider {provider} is not a builtin or plugin provider")

        with sessionmaker(bind=db.engine).begin() as session:
            custom_client_params = session.scalar(
                select(ToolOAuthTenantClient)
                .where(
                    ToolOAuthTenantClient.tenant_id == tenant_id,
                    ToolOAuthTenantClient.plugin_id == tool_provider.plugin_id,
                    ToolOAuthTenantClient.provider == tool_provider.provider_name,
                )
                .limit(1)
                .with_for_update()
            )

            existing_client = custom_client_params is not None
            invalidate = False

            # if the record does not exist, create a basic record
            if custom_client_params is None:
                custom_client_params = ToolOAuthTenantClient(
                    tenant_id=tenant_id,
                    plugin_id=tool_provider.plugin_id,
                    provider=tool_provider.provider_name,
                )
                session.add(custom_client_params)

            if client_params is not None or secret_updates is not None:
                schema = provider_controller.get_oauth_client_schema()
                encrypter, _ = create_provider_encrypter(
                    tenant_id=tenant_id,
                    config=[x.to_basic_provider_config() for x in schema],
                    cache=NoOpProviderCredentialCache(),
                )
                original_params = encrypter.decrypt(custom_client_params.oauth_params)
                new_params = merge_credentials(
                    schema=schema,
                    stored=original_params,
                    values=client_params or {},
                    secret_updates=secret_updates,
                )
                if new_params != original_params:
                    custom_client_params.encrypted_oauth_params = json.dumps(encrypter.encrypt(new_params))
                    invalidate = True

            if enable_oauth_custom_client is not None:
                invalidate = invalidate or (custom_client_params.enabled and not enable_oauth_custom_client)
                custom_client_params.enabled = enable_oauth_custom_client

            if existing_client and invalidate:
                EndUserConnectionRepository.disconnect_oauth_client_connections(
                    session,
                    tenant_id=tenant_id,
                    provider=str(tool_provider),
                    source=OAuthClientSource.WORKSPACE,
                    configuration_id=custom_client_params.id,
                )

        return {"result": "success"}

    @staticmethod
    def get_custom_oauth_client_params(tenant_id: str, provider: str):
        """Return the workspace OAuth client parameters with secret values masked."""
        return BuiltinToolManageService._mask_oauth_client_params(
            tenant_id,
            provider,
            BuiltinToolManageService._get_decrypted_custom_oauth_client_params(tenant_id, provider),
        )

    @staticmethod
    def _mask_oauth_client_params(tenant_id: str, provider: str, params: Mapping[str, Any]) -> Mapping[str, Any]:
        if not params:
            return {}
        provider_controller = ToolManager.get_builtin_provider(provider, tenant_id)
        encrypter, _ = create_provider_encrypter(
            tenant_id=tenant_id,
            config=[x.to_basic_provider_config() for x in provider_controller.get_oauth_client_schema()],
            cache=NoOpProviderCredentialCache(),
        )
        return encrypter.mask_plugin_credentials(params)

    @staticmethod
    def _get_decrypted_custom_oauth_client_params(tenant_id: str, provider: str) -> Mapping[str, Any]:
        """Return the decrypted workspace OAuth client parameters, or {} when none are saved.

        The result holds plaintext secrets and must be masked or described before it
        reaches a response.
        """
        with Session(db.engine) as session:
            tool_provider = ToolProviderID(provider)
            custom_oauth_client_params = session.scalar(
                select(ToolOAuthTenantClient)
                .where(
                    ToolOAuthTenantClient.tenant_id == tenant_id,
                    ToolOAuthTenantClient.plugin_id == tool_provider.plugin_id,
                    ToolOAuthTenantClient.provider == tool_provider.provider_name,
                )
                .limit(1)
            )
            if custom_oauth_client_params is None:
                return {}

            provider_controller = ToolManager.get_builtin_provider(provider, tenant_id)
            if not provider_controller:
                raise ToolProviderNotFoundError(f"Provider {provider} not found")

            if not isinstance(provider_controller, BuiltinToolProviderController):
                raise ValueError(f"Provider {provider} is not a builtin or plugin provider")

            encrypter, _ = create_provider_encrypter(
                tenant_id=tenant_id,
                config=[x.to_basic_provider_config() for x in provider_controller.get_oauth_client_schema()],
                cache=NoOpProviderCredentialCache(),
            )

            return encrypter.decrypt(custom_oauth_client_params.oauth_params)
