import hashlib
import json
import logging
import uuid
from collections.abc import Mapping
from datetime import datetime
from enum import StrEnum
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, Field
from sqlalchemy import Select, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core.entities.mcp_provider import IdentityMode, MCPAuthentication, MCPConfiguration, MCPProviderEntity
from core.helper import encrypter
from core.helper.provider_cache import NoOpProviderCredentialCache
from core.mcp.auth.auth_flow import auth
from core.mcp.auth_client import MCPClientWithAuthRetry
from core.mcp.entities import AuthActionType, AuthResult
from core.mcp.error import MCPAuthError, MCPError
from core.mcp.types import Tool as MCPTool
from core.tools.entities.api_entities import ToolProviderApiEntity
from core.tools.utils.encryption import ProviderConfigEncrypter
from models.tools import MCPToolProvider
from repositories.file.upload_file_repository import lock_and_validate_owned_upload_files_in_session
from services.tools.tools_transform_service import ToolTransformService

logger = logging.getLogger(__name__)

# Constants
UNCHANGED_SERVER_URL_PLACEHOLDER = "[__HIDDEN__]"
CLIENT_NAME = "Dify"
EMPTY_TOOLS_JSON = "[]"
EMPTY_CREDENTIALS_JSON = "{}"


class OAuthDataType(StrEnum):
    """Types of OAuth data that can be saved."""

    TOKENS = "tokens"
    CLIENT_INFO = "client_info"
    CODE_VERIFIER = "code_verifier"
    MIXED = "mixed"


class ReconnectResult(BaseModel):
    """Result of reconnecting to an MCP provider"""

    authed: bool = Field(description="Whether the provider is authenticated")
    tools: str = Field(description="JSON string of tool list")
    encrypted_credentials: str = Field(description="JSON string of encrypted credentials")


class ServerUrlValidationResult(BaseModel):
    """Result of server URL validation check"""

    needs_validation: bool
    validation_passed: bool = False
    reconnect_result: ReconnectResult | None = None
    encrypted_server_url: str | None = None
    server_url_hash: str | None = None

    @property
    def should_update_server_url(self) -> bool:
        """Check if server URL should be updated based on validation result"""
        return self.needs_validation and self.validation_passed and self.reconnect_result is not None


class ProviderUrlValidationData(BaseModel):
    """Data required for URL validation, extracted from database to perform network operations outside of session"""

    current_server_url_hash: str
    masked_headers: dict[str, str]
    timeout: float | None
    sse_read_timeout: float | None


class MCPToolManageService:
    """Service class for managing MCP tools and providers."""

    def __init__(self, session: Session):
        self._session = session

    # ========== Provider CRUD Operations ==========

    def get_provider_by_id(self, *, provider_id: str, tenant_id: str) -> MCPToolProvider:
        """
        Get MCP provider by its primary key.

        Args:
            provider_id: Provider primary key (UUID). Server identifiers are not
                accepted here — use get_provider_by_server_identifier instead.
            tenant_id: Tenant ID

        Returns:
            MCPToolProvider instance

        Raises:
            ValueError: If provider_id is not a UUID, or the provider does not exist
        """
        try:
            uuid.UUID(provider_id)
        except (AttributeError, TypeError, ValueError) as caught_error:
            raise ValueError("expected a valid UUID, but got: " + provider_id) from caught_error

        stmt = select(MCPToolProvider).where(MCPToolProvider.tenant_id == tenant_id, MCPToolProvider.id == provider_id)
        return self._scalar_one_provider(stmt)

    def get_provider_by_server_identifier(self, *, server_identifier: str, tenant_id: str) -> MCPToolProvider:
        """
        Get MCP provider by its tenant-scoped server identifier.

        Args:
            server_identifier: Server identifier (the runtime-facing reference)
            tenant_id: Tenant ID

        Returns:
            MCPToolProvider instance

        Raises:
            ValueError: If provider not found
        """
        stmt = select(MCPToolProvider).where(
            MCPToolProvider.tenant_id == tenant_id, MCPToolProvider.server_identifier == server_identifier
        )
        return self._scalar_one_provider(stmt)

    def _scalar_one_provider(self, stmt: Select[tuple[MCPToolProvider]]) -> MCPToolProvider:
        provider = self._session.scalar(stmt)
        if not provider:
            raise ValueError("MCP tool not found")
        return provider

    def get_provider_entity_by_id(self, *, provider_id: str, tenant_id: str) -> MCPProviderEntity:
        """Get provider entity by primary key."""
        return self.get_provider_by_id(provider_id=provider_id, tenant_id=tenant_id).to_entity()

    def get_provider_entity_by_server_identifier(self, *, server_identifier: str, tenant_id: str) -> MCPProviderEntity:
        """Get provider entity by server identifier."""
        return self.get_provider_by_server_identifier(
            server_identifier=server_identifier, tenant_id=tenant_id
        ).to_entity()

    def get_provider_by_persisted_reference(self, *, id_or_server_identifier: str, tenant_id: str) -> MCPToolProvider:
        """
        Resolve an MCP provider from a reference persisted in a graph or agent config.

        For backward compatibility. Previously, the id returned by the
        server is non-deterministic, depending on the query parameter,
        so we accept both primary key (id) and server identifier for any existing DSLs

        Raises:
            ValueError: If no provider matches the reference
        """
        try:
            uuid.UUID(id_or_server_identifier)
        except (AttributeError, TypeError, ValueError):
            # Not uuid-shaped, so it can only ever be a server identifier. Skipping
            # the primary-key lookup also keeps its "expected a valid UUID" error,
            # which would misdescribe a legitimate reference, out of this path.
            return self.get_provider_by_server_identifier(
                server_identifier=id_or_server_identifier, tenant_id=tenant_id
            )

        try:
            return self.get_provider_by_id(provider_id=id_or_server_identifier, tenant_id=tenant_id)
        except ValueError:
            # A server identifier is free text, so it may itself look like a uuid.
            return self.get_provider_by_server_identifier(
                server_identifier=id_or_server_identifier, tenant_id=tenant_id
            )

    def get_provider_entity_by_persisted_reference(
        self, *, id_or_server_identifier: str, tenant_id: str
    ) -> MCPProviderEntity:
        """Resolve a provider entity from a persisted graph or agent config reference.

        Accepts both meanings — see get_provider_by_persisted_reference.
        """
        return self.get_provider_by_persisted_reference(
            id_or_server_identifier=id_or_server_identifier, tenant_id=tenant_id
        ).to_entity()

    def create_provider(
        self,
        *,
        tenant_id: str,
        name: str,
        server_url: str,
        user_id: str,
        icon: str,
        icon_type: str,
        icon_background: str,
        server_identifier: str,
        configuration: MCPConfiguration,
        authentication: MCPAuthentication | None = None,
        headers: dict[str, str] | None = None,
        identity_mode: IdentityMode = IdentityMode.OFF,
    ) -> ToolProviderApiEntity:
        """Create a new MCP provider."""
        # Validate URL format
        if not self._is_valid_url(server_url):
            raise ValueError("Server URL is not valid.")

        server_url_hash = hashlib.sha256(server_url.encode()).hexdigest()

        # Check for existing provider
        self._check_provider_exists(tenant_id, name, server_url_hash, server_identifier)

        # Encrypt sensitive data
        encrypted_server_url = encrypter.encrypt_token(tenant_id, server_url)
        encrypted_headers = self._prepare_encrypted_dict(headers, tenant_id) if headers else None
        encrypted_credentials = None
        if authentication is not None and authentication.client_id:
            encrypted_credentials = self._build_and_encrypt_credentials(
                authentication.client_id, authentication.client_secret, tenant_id
            )

        # Create provider
        if icon_type != "emoji" and icon:
            lock_and_validate_owned_upload_files_in_session(
                self._session,
                tenant_id=tenant_id,
                upload_file_ids=(icon,),
            )
        mcp_tool = MCPToolProvider(
            tenant_id=tenant_id,
            name=name,
            server_url=encrypted_server_url,
            server_url_hash=server_url_hash,
            user_id=user_id,
            authed=False,
            tools=EMPTY_TOOLS_JSON,
            icon=self._prepare_icon(icon, icon_type, icon_background),
            server_identifier=server_identifier,
            timeout=configuration.timeout,
            sse_read_timeout=configuration.sse_read_timeout,
            encrypted_headers=encrypted_headers,
            encrypted_credentials=encrypted_credentials,
            identity_mode=identity_mode,
        )

        self._session.add(mcp_tool)
        self._session.flush()

        mcp_providers = ToolTransformService.mcp_provider_to_user_provider(mcp_tool, session=self._session)
        return mcp_providers

    def update_provider(
        self,
        *,
        tenant_id: str,
        provider_id: str,
        name: str,
        server_url: str,
        icon: str,
        icon_type: str,
        icon_background: str,
        server_identifier: str,
        headers: dict[str, str] | None = None,
        configuration: MCPConfiguration,
        authentication: MCPAuthentication | None = None,
        validation_result: ServerUrlValidationResult | None = None,
        identity_mode: IdentityMode = IdentityMode.OFF,
    ) -> None:
        """
        Update an MCP provider.

        Args:
            validation_result: Pre-validation result from validate_server_url_standalone.
                              If provided and contains reconnect_result, it will be used
                              instead of performing network operations.
        """
        mcp_provider = self.get_provider_by_id(provider_id=provider_id, tenant_id=tenant_id)
        self._session.refresh(mcp_provider, with_for_update=True)
        previous_icon = mcp_provider.icon

        # Check for duplicate name (excluding current provider)
        if name != mcp_provider.name:
            stmt = select(MCPToolProvider).where(
                MCPToolProvider.tenant_id == tenant_id,
                MCPToolProvider.name == name,
                MCPToolProvider.id != provider_id,
            )
            existing_provider = self._session.scalar(stmt)
            if existing_provider:
                raise ValueError(f"MCP tool {name} already exists")

        # Get URL update data from validation result
        encrypted_server_url = None
        server_url_hash = None
        reconnect_result = None

        if validation_result and validation_result.encrypted_server_url:
            # Use all data from validation result
            encrypted_server_url = validation_result.encrypted_server_url
            server_url_hash = validation_result.server_url_hash
            reconnect_result = validation_result.reconnect_result

        try:
            # Update basic fields
            mcp_provider.updated_at = datetime.now()
            mcp_provider.name = name
            if icon_type != "emoji" and icon and icon != previous_icon:
                lock_and_validate_owned_upload_files_in_session(
                    self._session,
                    tenant_id=tenant_id,
                    upload_file_ids=(icon,),
                )
            mcp_provider.icon = self._prepare_icon(icon, icon_type, icon_background)
            mcp_provider.server_identifier = server_identifier

            # Update server URL if changed
            server_url_changed = server_url_hash is not None and server_url_hash != mcp_provider.server_url_hash
            if encrypted_server_url and server_url_hash:
                mcp_provider.server_url = encrypted_server_url
                mcp_provider.server_url_hash = server_url_hash

                if reconnect_result:
                    mcp_provider.authed = reconnect_result.authed
                    mcp_provider.tools = reconnect_result.tools
                    mcp_provider.encrypted_credentials = reconnect_result.encrypted_credentials

            # Update optional configuration fields
            self._update_optional_fields(mcp_provider, configuration)

            # Update headers if provided
            if headers is not None:
                mcp_provider.encrypted_headers = self._process_headers(
                    headers, mcp_provider, tenant_id, server_url_changed=server_url_changed
                )

            # Update credentials if provided
            if authentication and authentication.client_id:
                mcp_provider.encrypted_credentials = self._process_credentials(authentication, mcp_provider, tenant_id)

            # Update user-identity forwarding mode. The controller has already
            # resolved "leave unchanged" and applied the Enterprise-edition gate,
            # so this is always a concrete, vetted value.
            mcp_provider.identity_mode = identity_mode

            # Flush changes to database
            self._session.flush()

        except IntegrityError as e:
            self._handle_integrity_error(e, name, server_url, server_identifier)

    def delete_provider(self, *, tenant_id: str, provider_id: str) -> None:
        """Delete an MCP provider."""
        mcp_tool = self.get_provider_by_id(provider_id=provider_id, tenant_id=tenant_id)
        self._session.delete(mcp_tool)

    def list_providers(self, *, tenant_id: str, include_sensitive: bool = True) -> list[ToolProviderApiEntity]:
        """List all MCP providers for a tenant.

        Args:
            tenant_id: Tenant ID
            include_sensitive: If False, skip expensive decryption operations (default: True for backward compatibility)
        """
        from models.account import Account

        stmt = select(MCPToolProvider).where(MCPToolProvider.tenant_id == tenant_id).order_by(MCPToolProvider.name)
        mcp_providers = self._session.scalars(stmt).all()

        if not mcp_providers:
            return []

        # Batch query all users to avoid N+1 problem
        user_ids = {provider.user_id for provider in mcp_providers}
        users = self._session.scalars(select(Account).where(Account.id.in_(user_ids))).all()
        user_name_map = {user.id: user.name for user in users}

        return [
            ToolTransformService.mcp_provider_to_user_provider(
                provider,
                user_name=user_name_map.get(provider.user_id),
                include_sensitive=include_sensitive,
                session=self._session,
            )
            for provider in mcp_providers
        ]

    # ========== Tool Operations ==========

    def list_provider_tools(self, *, tenant_id: str, provider_id: str) -> ToolProviderApiEntity:
        """List tools from remote MCP server."""
        # Load provider and convert to entity
        db_provider = self.get_provider_by_id(provider_id=provider_id, tenant_id=tenant_id)
        provider_entity = db_provider.to_entity()

        # Verify authentication
        if not provider_entity.authed:
            raise ValueError("Please auth the tool first")

        # Prepare headers with auth token
        headers = self._prepare_auth_headers(provider_entity)

        # Retrieve tools from remote server
        server_url = provider_entity.decrypt_server_url()
        try:
            tools = self._retrieve_remote_mcp_tools(server_url, headers, provider_entity)
        except MCPError as e:
            raise ValueError(f"Failed to connect to MCP server: {e}") from e

        # Update database with retrieved tools (ensure description is a non-null string)
        tools_payload = []
        for tool in tools:
            data = tool.model_dump()
            if data.get("description") is None:
                data["description"] = ""
            tools_payload.append(data)
        db_provider.tools = json.dumps(tools_payload)
        db_provider.authed = True
        db_provider.updated_at = datetime.now()
        self._session.flush()

        # Build API response
        return self._build_tool_provider_response(db_provider, provider_entity, tools)

    # ========== OAuth and Credentials Operations ==========

    def update_provider_credentials(
        self, *, provider_id: str, tenant_id: str, credentials: dict[str, Any], authed: bool | None = None
    ) -> None:
        """
        Update provider credentials with encryption.

        Args:
            provider_id: Provider ID
            tenant_id: Tenant ID
            credentials: Credentials to save
            authed: Whether provider is authenticated (None means keep current state)
        """
        from core.tools.mcp_tool.provider import MCPToolProviderController

        # Get provider from current session
        provider = self.get_provider_by_id(provider_id=provider_id, tenant_id=tenant_id)

        # Encrypt new credentials
        provider_controller = MCPToolProviderController.from_db(provider)
        tool_configuration = ProviderConfigEncrypter(
            tenant_id=provider.tenant_id,
            config=list(provider_controller.get_credentials_schema()),
            provider_config_cache=NoOpProviderCredentialCache(),
        )
        encrypted_credentials = tool_configuration.encrypt(credentials)

        # Update provider
        provider.updated_at = datetime.now()
        provider.encrypted_credentials = json.dumps({**provider.credentials, **encrypted_credentials})

        if authed is not None:
            provider.authed = authed
            if not authed:
                provider.tools = EMPTY_TOOLS_JSON

        # Flush changes to database
        self._session.flush()

    def save_oauth_data(
        self, provider_id: str, tenant_id: str, data: dict[str, Any], data_type: OAuthDataType = OAuthDataType.MIXED
    ) -> None:
        """
        Save OAuth-related data (tokens, client info, code verifier).

        Args:
            provider_id: Provider ID
            tenant_id: Tenant ID
            data: Data to save (tokens, client info, or code verifier)
            data_type: Type of OAuth data to save
        """
        # Determine if this makes the provider authenticated
        authed = (
            data_type == OAuthDataType.TOKENS or (data_type == OAuthDataType.MIXED and "access_token" in data) or None
        )

        # update_provider_credentials will validate provider existence
        self.update_provider_credentials(provider_id=provider_id, tenant_id=tenant_id, credentials=data, authed=authed)

    def clear_provider_credentials(self, *, provider_id: str, tenant_id: str) -> None:
        """
        Clear all credentials for a provider.

        Args:
            provider_id: Provider ID
            tenant_id: Tenant ID
        """
        # Get provider from current session
        provider = self.get_provider_by_id(provider_id=provider_id, tenant_id=tenant_id)

        provider.tools = EMPTY_TOOLS_JSON
        provider.encrypted_credentials = EMPTY_CREDENTIALS_JSON
        provider.updated_at = datetime.now()
        provider.authed = False

    # ========== Private Helper Methods ==========

    def _check_provider_exists(self, tenant_id: str, name: str, server_url_hash: str, server_identifier: str) -> None:
        """Check if provider with same attributes already exists."""
        stmt = select(MCPToolProvider).where(
            MCPToolProvider.tenant_id == tenant_id,
            or_(
                MCPToolProvider.name == name,
                MCPToolProvider.server_url_hash == server_url_hash,
                MCPToolProvider.server_identifier == server_identifier,
            ),
        )
        existing_provider = self._session.scalar(stmt)

        if existing_provider:
            if existing_provider.name == name:
                raise ValueError(f"MCP tool {name} already exists")
            if existing_provider.server_url_hash == server_url_hash:
                raise ValueError("MCP tool with this server URL already exists")
            if existing_provider.server_identifier == server_identifier:
                raise ValueError(f"MCP tool {server_identifier} already exists")

    def _prepare_icon(self, icon: str, icon_type: str, icon_background: str) -> str:
        """Prepare icon data for storage."""
        if icon_type == "emoji":
            return json.dumps({"content": icon, "background": icon_background})
        return icon

    def _encrypt_dict_fields(self, data: dict[str, Any], secret_fields: list[str], tenant_id: str) -> Mapping[str, str]:
        """Encrypt specified fields in a dictionary.

        Args:
            data: Dictionary containing data to encrypt
            secret_fields: List of field names to encrypt
            tenant_id: Tenant ID for encryption

        Returns:
            JSON string of encrypted data
        """
        from core.entities.provider_entities import BasicProviderConfig, ProviderConfigType
        from core.tools.utils.encryption import create_provider_encrypter

        # Create config for secret fields
        config = [BasicProviderConfig(type=ProviderConfigType.SECRET_INPUT, name=field) for field in secret_fields]

        encrypter_instance, _ = create_provider_encrypter(
            tenant_id=tenant_id,
            config=config,
            cache=NoOpProviderCredentialCache(),
        )

        encrypted_data = encrypter_instance.encrypt(data)
        return encrypted_data

    def _prepare_encrypted_dict(self, headers: dict[str, str], tenant_id: str) -> str:
        """Encrypt headers and prepare for storage."""
        # All headers are treated as secret
        return json.dumps(self._encrypt_dict_fields(headers, list(headers.keys()), tenant_id))

    def _prepare_auth_headers(self, provider_entity: MCPProviderEntity) -> dict[str, str]:
        """Prepare headers with OAuth token if available."""
        headers = provider_entity.decrypt_headers()
        tokens = provider_entity.retrieve_tokens()
        if tokens:
            headers["Authorization"] = f"{tokens.token_type.capitalize()} {tokens.access_token}"
        return headers

    def _retrieve_remote_mcp_tools(
        self,
        server_url: str,
        headers: dict[str, str],
        provider_entity: MCPProviderEntity,
    ):
        """Retrieve tools from remote MCP server."""
        with MCPClientWithAuthRetry(
            server_url=server_url,
            headers=headers,
            timeout=provider_entity.timeout,
            sse_read_timeout=provider_entity.sse_read_timeout,
            provider_entity=provider_entity,
        ) as mcp_client:
            return mcp_client.list_tools()

    _ACTION_TO_OAUTH: dict[AuthActionType, OAuthDataType] = {
        AuthActionType.SAVE_CLIENT_INFO: OAuthDataType.CLIENT_INFO,
        AuthActionType.SAVE_TOKENS: OAuthDataType.TOKENS,
        AuthActionType.SAVE_CODE_VERIFIER: OAuthDataType.CODE_VERIFIER,
    }

    def execute_auth_actions(self, auth_result: AuthResult) -> dict[str, str]:
        """
        Execute the actions returned by the auth function.

        This method processes the AuthResult and performs the necessary database operations.

        Args:
            auth_result: The result from the auth function

        Returns:
            The response from the auth result
        """
        for action in auth_result.actions:
            if action.provider_id is None or action.tenant_id is None:
                continue

            oauth_type = self._ACTION_TO_OAUTH.get(action.action_type)
            if oauth_type is not None:
                self.save_oauth_data(action.provider_id, action.tenant_id, action.data, oauth_type)

        return auth_result.response

    def auth_with_actions(
        self,
        provider_entity: MCPProviderEntity,
        authorization_code: str | None = None,
        resource_metadata_url: str | None = None,
        scope_hint: str | None = None,
    ) -> dict[str, str]:
        """
        Perform authentication and execute all resulting actions.

        This method is used by MCPClientWithAuthRetry for automatic re-authentication.

        Args:
            provider_entity: The MCP provider entity
            authorization_code: Optional authorization code
            resource_metadata_url: Optional Protected Resource Metadata URL from WWW-Authenticate
            scope_hint: Optional scope hint from WWW-Authenticate header

        Returns:
            Response dictionary from auth result
        """
        auth_result = auth(
            provider_entity,
            authorization_code,
            resource_metadata_url=resource_metadata_url,
            scope_hint=scope_hint,
        )
        return self.execute_auth_actions(auth_result)

    def get_provider_for_url_validation(self, *, tenant_id: str, provider_id: str) -> ProviderUrlValidationData:
        """
        Get provider data required for URL validation.
        This method performs database read and should be called within a session.

        Returns:
            ProviderUrlValidationData: Data needed for standalone URL validation
        """
        provider = self.get_provider_by_id(provider_id=provider_id, tenant_id=tenant_id)
        provider_entity = provider.to_entity()
        return ProviderUrlValidationData(
            current_server_url_hash=provider.server_url_hash,
            masked_headers=provider_entity.masked_headers(),
            timeout=provider_entity.timeout,
            sse_read_timeout=provider_entity.sse_read_timeout,
        )

    @staticmethod
    def validate_server_url_standalone(
        *,
        tenant_id: str,
        new_server_url: str,
        headers: Mapping[str, str],
        validation_data: ProviderUrlValidationData,
    ) -> ServerUrlValidationResult:
        """
        Validate server URL change by attempting to connect to the new server.
        This method performs network operations and MUST be called OUTSIDE of any database session
        to avoid holding locks during network I/O.

        Args:
            tenant_id: Tenant ID for encryption
            new_server_url: The new server URL to validate
            headers: The headers sent with the new URL; the new server is tested with exactly these
            validation_data: Provider data obtained from get_provider_for_url_validation

        Returns:
            ServerUrlValidationResult: Validation result with connection status and tools if successful

        Raises:
            ValueError: the URL is not valid, the new server refuses the connection, or the URL changes while a
                header still holds its masked value, which would hand the saved secret to the new server
        """
        # Handle hidden/unchanged URL
        if UNCHANGED_SERVER_URL_PLACEHOLDER in new_server_url:
            return ServerUrlValidationResult(needs_validation=False)

        # Validate URL format
        parsed = urlparse(new_server_url)
        if not all([parsed.scheme, parsed.netloc]) or parsed.scheme not in ["http", "https"]:
            raise ValueError("Server URL is not valid.")

        # Always encrypt and hash the URL
        encrypted_server_url = encrypter.encrypt_token(tenant_id, new_server_url)
        new_server_url_hash = hashlib.sha256(new_server_url.encode()).hexdigest()

        # Check if URL is actually different
        if new_server_url_hash == validation_data.current_server_url_hash:
            # URL hasn't changed, but still return the encrypted data
            return ServerUrlValidationResult(
                needs_validation=False,
                encrypted_server_url=encrypted_server_url,
                server_url_hash=new_server_url_hash,
            )

        still_masked = [
            name for name, value in headers.items() if value and value == validation_data.masked_headers.get(name)
        ]
        if still_masked:
            raise ValueError(f"The server URL changed, so enter these headers again: {', '.join(still_masked)}")

        # Perform network validation - this is the expensive operation that should be outside session
        reconnect_result = MCPToolManageService._reconnect_with_url(
            server_url=new_server_url,
            headers=dict(headers),
            timeout=validation_data.timeout,
            sse_read_timeout=validation_data.sse_read_timeout,
        )
        return ServerUrlValidationResult(
            needs_validation=True,
            validation_passed=True,
            reconnect_result=reconnect_result,
            encrypted_server_url=encrypted_server_url,
            server_url_hash=new_server_url_hash,
        )

    @staticmethod
    def reconnect_with_url(
        *,
        server_url: str,
        headers: dict[str, str],
        timeout: float | None,
        sse_read_timeout: float | None,
    ) -> ReconnectResult:
        return MCPToolManageService._reconnect_with_url(
            server_url=server_url,
            headers=headers,
            timeout=timeout,
            sse_read_timeout=sse_read_timeout,
        )

    @staticmethod
    def _reconnect_with_url(
        *,
        server_url: str,
        headers: dict[str, str],
        timeout: float | None,
        sse_read_timeout: float | None,
    ) -> ReconnectResult:
        """
        Attempt to connect to MCP server with given URL.
        This is a static method that performs network I/O without database access.
        """
        from core.mcp.mcp_client import MCPClient

        try:
            with MCPClient(
                server_url=server_url,
                headers=headers,
                timeout=timeout,
                sse_read_timeout=sse_read_timeout,
            ) as mcp_client:
                tools = mcp_client.list_tools()
                # Ensure tool descriptions are non-null in payload
                tools_payload = []
                for t in tools:
                    d = t.model_dump()
                    if d.get("description") is None:
                        d["description"] = ""
                    tools_payload.append(d)
                return ReconnectResult(
                    authed=True,
                    tools=json.dumps(tools_payload),
                    encrypted_credentials=EMPTY_CREDENTIALS_JSON,
                )
        except MCPAuthError:
            return ReconnectResult(authed=False, tools=EMPTY_TOOLS_JSON, encrypted_credentials=EMPTY_CREDENTIALS_JSON)
        except MCPError as e:
            raise ValueError(f"Failed to re-connect MCP server: {e}") from e

    def _build_tool_provider_response(
        self, db_provider: MCPToolProvider, provider_entity: MCPProviderEntity, tools: list[MCPTool]
    ) -> ToolProviderApiEntity:
        """Build API response for tool provider."""
        user = db_provider.load_user(self._session)
        user_name = user.name if user else None
        response = provider_entity.to_api_response(
            user_name=user_name,
        )
        response["tools"] = ToolTransformService.mcp_tool_to_user_tool(
            db_provider, tools, user_name=user_name, session=self._session
        )
        response["plugin_unique_identifier"] = provider_entity.server_identifier
        return ToolProviderApiEntity(**response)

    def _handle_integrity_error(
        self, error: IntegrityError, name: str, server_url: str, server_identifier: str
    ) -> None:
        """Handle database integrity errors with user-friendly messages."""
        error_msg = str(error.orig)
        if "unique_mcp_provider_name" in error_msg:
            raise ValueError(f"MCP tool {name} already exists")
        if "unique_mcp_provider_server_url" in error_msg:
            raise ValueError(f"MCP tool {server_url} already exists")
        if "unique_mcp_provider_server_identifier" in error_msg:
            raise ValueError(f"MCP tool {server_identifier} already exists")
        raise error

    def _is_valid_url(self, url: str) -> bool:
        """Validate URL format."""
        if not url:
            return False
        try:
            parsed = urlparse(url)
            return all([parsed.scheme, parsed.netloc]) and parsed.scheme in ["http", "https"]
        except (ValueError, TypeError):
            return False

    def _update_optional_fields(self, mcp_provider: MCPToolProvider, configuration: MCPConfiguration) -> None:
        """Update optional configuration fields using setattr for cleaner code."""
        field_mapping = {"timeout": configuration.timeout, "sse_read_timeout": configuration.sse_read_timeout}

        for field, value in field_mapping.items():
            if value is not None:
                setattr(mcp_provider, field, value)

    def _process_headers(
        self, headers: dict[str, str], mcp_provider: MCPToolProvider, tenant_id: str, *, server_url_changed: bool
    ) -> str | None:
        """Process headers update, handling empty dict to clear headers.

        A masked value keeps the saved one only while the URL stays the same: a saved secret never follows the
        provider to a new server.
        """
        if not headers:
            return None
        if server_url_changed:
            return self._prepare_encrypted_dict(headers, tenant_id)

        # Merge with existing headers to preserve masked values
        final_headers = self._merge_headers_with_masked(incoming_headers=headers, mcp_provider=mcp_provider)
        return self._prepare_encrypted_dict(final_headers, tenant_id)

    def _process_credentials(
        self, authentication: MCPAuthentication, mcp_provider: MCPToolProvider, tenant_id: str
    ) -> str:
        """Process credentials update, handling masked values.

        Postcondition: the returned encrypted_credentials payload preserves the
        stored OAuth client identity and any active OAuth tokens whenever the
        incoming values are the masked echoes of the stored credentials, and
        describes the new values otherwise.
        """
        client_information = self._merge_credentials_with_masked(
            authentication.client_id, authentication.client_secret, mcp_provider, tenant_id
        )
        if client_information is None:
            # Unchanged masked echo: keep the stored payload exactly as persisted
            # instead of re-serializing client_information, which would drop the
            # top-level OAuth tokens (access_token, refresh_token, ...).
            return mcp_provider.encrypted_credentials or EMPTY_CREDENTIALS_JSON
        return json.dumps({"client_information": client_information})

    def _merge_headers_with_masked(
        self, incoming_headers: dict[str, str], mcp_provider: MCPToolProvider
    ) -> dict[str, str]:
        """Merge incoming headers with existing ones, preserving unchanged masked values.

        Args:
            incoming_headers: Headers from frontend (may contain masked values)
            mcp_provider: The MCP provider instance

        Returns:
            Final headers dict with proper values (original for unchanged masked, new for changed)
        """
        mcp_provider_entity = mcp_provider.to_entity()
        existing_decrypted = mcp_provider_entity.decrypt_headers()
        existing_masked = mcp_provider_entity.masked_headers()

        return {
            key: (str(existing_decrypted[key]) if key in existing_masked and value == existing_masked[key] else value)
            for key, value in incoming_headers.items()
            if key in existing_decrypted or value != existing_masked.get(key)
        }

    def _merge_credentials_with_masked(
        self,
        client_id: str,
        client_secret: str | None,
        mcp_provider: MCPToolProvider,
        tenant_id: str,
    ) -> dict[str, Any] | None:
        """Merge incoming credentials with existing ones, preserving unchanged masked values.

        The console echoes the masked client_id/client_secret back whenever the user
        edits any provider parameter without retyping the OAuth credentials, so
        values equal to the stored masks are restored from the decrypted nested
        client_information instead of being persisted verbatim. Persisting the
        masked echo would break every later OAuth authorization with
        "Client not found" (issue #45210).

        Args:
            client_id: Client ID from the request (may be a masked echo)
            client_secret: Client secret from the request (may be a masked echo or None)
            mcp_provider: The MCP provider instance
            tenant_id: Tenant ID used to encrypt a newly entered client secret

        Returns:
            The nested client_information mapping to persist: None when both
            incoming values are unchanged echoes, telling the caller to keep the
            stored encrypted_credentials verbatim (which also preserves active
            OAuth tokens), or a fresh manually-registered record for the new
            values otherwise.
        """
        mcp_provider_entity = mcp_provider.to_entity()
        stored_client_information = mcp_provider_entity.decrypt_credentials().get("client_information")

        # A nested record without a client_id cannot be restored from masks; rebuild it.
        if not isinstance(stored_client_information, dict) or not stored_client_information.get("client_id"):
            return self._build_client_information(client_id, client_secret, tenant_id)

        existing_client_information = mcp_provider_entity.retrieve_client_information()
        if existing_client_information is None:
            return self._build_client_information(client_id, client_secret, tenant_id)

        existing_masked = mcp_provider_entity.masked_credentials()

        # Check if client_id is masked and unchanged
        client_id_unchanged = bool(existing_masked.get("client_id")) and client_id == existing_masked["client_id"]
        if client_id_unchanged:
            client_id = existing_client_information.client_id

        # Check if client_secret is masked and unchanged. With no stored secret,
        # the request counts as unchanged only when it sends no secret at all.
        stored_masked_secret = existing_masked.get("client_secret")
        client_secret_unchanged = (
            client_secret == stored_masked_secret if stored_masked_secret else client_secret is None
        )
        if client_secret_unchanged:
            client_secret = existing_client_information.client_secret

        if client_id_unchanged and client_secret_unchanged:
            # Nothing changed: signal the caller to keep the stored payload
            # exactly as persisted so registration metadata (grant_types,
            # redirect_uris, is_dynamic_registration) and active OAuth tokens
            # are neither rewritten nor dropped.
            return None

        return self._build_client_information(client_id, client_secret, tenant_id)

    def _build_and_encrypt_credentials(self, client_id: str, client_secret: str | None, tenant_id: str) -> str:
        """Build credentials and encrypt sensitive fields."""
        return json.dumps({"client_information": self._build_client_information(client_id, client_secret, tenant_id)})

    def _build_client_information(self, client_id: str, client_secret: str | None, tenant_id: str) -> dict[str, Any]:
        """Build a nested client_information record for manually entered credentials.

        A fresh record always describes a manually registered client: its values
        were typed by the user, so registration metadata from a previous dynamic
        registration no longer describes this client.

        Args:
            client_id: Client ID to store in plaintext
            client_secret: Client secret to encrypt, or None for no secret
            tenant_id: Tenant ID used to encrypt the client secret

        Returns:
            The nested client_information mapping with the secret encrypted.
        """
        # Create a flat structure with all credential data
        credentials_data = {
            "client_id": client_id,
            "client_name": CLIENT_NAME,
            "is_dynamic_registration": False,
        }
        secret_fields = []
        if client_secret is not None:
            credentials_data["encrypted_client_secret"] = client_secret
            secret_fields = ["encrypted_client_secret"]
        return dict(self._encrypt_dict_fields(credentials_data, secret_fields, tenant_id))
