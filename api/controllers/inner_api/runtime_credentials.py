"""Inner API endpoints for runtime credential resolution.

Called by Enterprise while resolving AppRunner runtime artifacts. The endpoint
returns decrypted model and tool credentials for in-memory runtime use only.
"""

import json
import logging
from collections.abc import Callable
from json import JSONDecodeError
from typing import Any, Protocol
from uuid import UUID

from flask_restx import Api, Resource
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from controllers.common.fields import SimpleMessageResponse
from controllers.common.schema import (
    register_response_schema_models,
    register_schema_model,
)
from controllers.console.wraps import model_validate, setup_required
from controllers.inner_api import inner_api_ns
from controllers.inner_api.wraps import enterprise_inner_api_only
from core.db.session_factory import session_factory
from core.entities.mcp_provider import IdentityMode
from core.entities.provider_configuration import ProviderConfigurations
from core.entities.provider_entities import BasicProviderConfig
from core.helper import encrypter
from core.helper.provider_cache import ToolProviderCredentialsCache
from core.helper.provider_encryption import (
    ProviderConfigCache,
    ProviderConfigEncrypter,
    create_provider_encrypter,
)
from core.plugin.impl.model_runtime_factory import create_plugin_provider_manager
from core.tools.builtin_tool.provider import BuiltinToolProviderController
from core.tools.plugin_tool.provider import PluginToolProviderController
from core.tools.tool_manager import ToolManager
from extensions.application_services.mcp import mcp_credential_service
from fields.base import ResponseModel
from models.provider import ProviderCredential
from models.tools import ApiToolProvider, BuiltinToolProvider
from services.credentials.api_tool_runtime import load_api_tool_provider as default_load_api_tool_provider
from services.credentials.mcp_runtime import MCPCredentialUnavailableError, mcp_credential_digest
from services.credentials.refresh import CredentialRefreshUnavailableError

logger = logging.getLogger(__name__)

_KIND_MODEL = "model"
_KIND_TOOL = "tool"
_KIND_API = "api"
_API_AUTH_HEADER_TYPES = ("api_key_header", "api_key")
_API_AUTH_HEADER_PREFIXES = ("basic", "bearer", "custom")

# (body, status) pair returned by a resolver helper when resolution fails.
ResolveError = tuple[dict[str, str], int]

type BuiltinToolProviderResolver = Callable[[str, str], BuiltinToolProviderController | PluginToolProviderController]
type ApiToolProviderResolver = Callable[[Session, str, str], ApiToolProvider | None]


class _TokenDecryptor(Protocol):
    def __call__(self, *, tenant_id: str, token: str) -> str: ...


class _ProviderEncrypterFactory(Protocol):
    def __call__(
        self,
        *,
        tenant_id: str,
        config: list[BasicProviderConfig],
        cache: ProviderConfigCache,
    ) -> tuple[ProviderConfigEncrypter, ProviderConfigCache]: ...


class InnerRuntimeCredentialResolveItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    credential_id: str = Field(description="Credential id")
    provider: str = Field(description="Runtime provider identifier, for example langgenius/openai/openai")
    kind: str = Field(description="Credential kind: 'model', 'tool', 'mcp' or 'api'")
    failed_credential_digest: str = Field(default="", pattern=r"^(?:[0-9a-f]{64})?$")


class InnerRuntimeCredentialsResolvePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tenant_id: str = Field(description="Workspace id")
    credentials: list[InnerRuntimeCredentialResolveItem] = Field(default_factory=list)


class InnerRuntimeCredentialResponse(ResponseModel):
    credential_id: str
    provider: str
    kind: str
    values: dict[str, Any]
    identity_mode: IdentityMode | None = Field(
        default=None,
        description="MCP only: run owner expands raw header templates and issues run-scoped identity tokens.",
    )
    api_tools_str: str | None = Field(
        default=None,
        description="API tool only: raw tools_str JSON from ApiToolProvider for runtime contract checks.",
    )


class InnerRuntimeCredentialsResolveResponse(ResponseModel):
    credentials: list[InnerRuntimeCredentialResponse] = Field(default_factory=list)


register_schema_model(inner_api_ns, InnerRuntimeCredentialsResolvePayload)
register_response_schema_models(inner_api_ns, InnerRuntimeCredentialResponse, InnerRuntimeCredentialsResolveResponse)


@inner_api_ns.route("/enterprise/credentials/resolve")
class EnterpriseRuntimeCredentialsResolve(Resource):
    def __init__(
        self,
        api: Api | None = None,
        *,
        load_model_configurations: Callable[[str], ProviderConfigurations] | None = None,
        decrypt_token: _TokenDecryptor | None = None,
        load_builtin_tool_provider: BuiltinToolProviderResolver | None = None,
        load_api_tool_provider: ApiToolProviderResolver | None = None,
        provider_encrypter_factory: _ProviderEncrypterFactory | None = None,
    ) -> None:
        super().__init__(api=api)
        self._load_model_configurations = load_model_configurations
        self._decrypt_token = decrypt_token
        self._load_builtin_tool_provider = load_builtin_tool_provider
        self._load_api_tool_provider = load_api_tool_provider
        self._provider_encrypter_factory = provider_encrypter_factory

    @setup_required
    @enterprise_inner_api_only
    @inner_api_ns.doc("enterprise_runtime_credentials_resolve")
    @inner_api_ns.expect(inner_api_ns.models[InnerRuntimeCredentialsResolvePayload.__name__])
    @inner_api_ns.response(
        200, "Credentials resolved", inner_api_ns.models[InnerRuntimeCredentialsResolveResponse.__name__]
    )
    @inner_api_ns.response(
        400, "Invalid request or credential config", inner_api_ns.models[SimpleMessageResponse.__name__]
    )
    @inner_api_ns.response(404, "Provider or credential not found", inner_api_ns.models[SimpleMessageResponse.__name__])
    @model_validate(InnerRuntimeCredentialsResolvePayload)
    def post(self, args: InnerRuntimeCredentialsResolvePayload):
        if not args.credentials:
            return InnerRuntimeCredentialsResolveResponse(credentials=[]).model_dump(mode="json"), 200

        # Model resolution shares one provider configuration set; build it lazily
        # so a tool-only request never pays for the plugin daemon round trip.
        model_configurations: ProviderConfigurations | None = None

        resolved: list[InnerRuntimeCredentialResponse] = []
        for item in args.credentials:
            identity_mode = None
            api_tools_str = None
            if item.kind == _KIND_MODEL:
                if model_configurations is None:
                    if self._load_model_configurations is not None:
                        model_configurations = self._load_model_configurations(args.tenant_id)
                    else:
                        provider_manager = create_plugin_provider_manager(tenant_id=args.tenant_id)
                        model_configurations = provider_manager.get_configurations(args.tenant_id)
                with session_factory.create_session() as session:
                    values, error = _resolve_model(
                        session,
                        args.tenant_id,
                        model_configurations,
                        item,
                        decrypt_token=self._decrypt_token,
                    )
            elif item.kind == _KIND_TOOL:
                with session_factory.create_session() as session:
                    values, error = _resolve_tool(
                        session,
                        args.tenant_id,
                        item,
                        load_builtin_tool_provider=self._load_builtin_tool_provider,
                        provider_encrypter_factory=self._provider_encrypter_factory,
                    )
            elif item.kind == _KIND_API:
                with session_factory.create_session() as session:
                    values, api_tools_str, error = _resolve_api(
                        session,
                        args.tenant_id,
                        item,
                        load_api_tool_provider=self._load_api_tool_provider,
                        decrypt_token=self._decrypt_token,
                    )
            elif item.kind == "mcp":
                try:
                    values = mcp_credential_service().resolve(
                        workspace_id=args.tenant_id,
                        provider=item.provider,
                        credential_id=item.credential_id,
                        failed_credential_digest=item.failed_credential_digest,
                    )
                    identity_mode = values["identity_mode"]
                    provider_oauth = values["provider_oauth"]
                    values = {key: values[key] for key in ("server_url", "headers")}
                    if provider_oauth:
                        values["credential_version"] = mcp_credential_digest(values)
                    error = None
                except MCPCredentialUnavailableError:
                    return {
                        "message": "Authorize the MCP provider in the Dify console.",
                        "cause": "reauthorization_required",
                    }, 404
                except CredentialRefreshUnavailableError:
                    return {"message": "MCP credential refresh is temporarily unavailable."}, 503
            else:
                return {"message": f"unsupported credential kind '{item.kind}'"}, 400

            if values is None:
                return error
            resolved.append(
                InnerRuntimeCredentialResponse(
                    credential_id=item.credential_id,
                    kind=item.kind,
                    provider=item.provider,
                    values=values,
                    identity_mode=identity_mode,
                    api_tools_str=api_tools_str,
                )
            )

        return InnerRuntimeCredentialsResolveResponse(credentials=resolved).model_dump(
            mode="json", exclude_none=True
        ), 200


def _resolve_model(
    session: Session,
    tenant_id: str,
    provider_configurations: ProviderConfigurations,
    item: InnerRuntimeCredentialResolveItem,
    *,
    decrypt_token: _TokenDecryptor | None = None,
) -> tuple[dict[str, Any] | None, ResolveError | None]:
    provider_configuration = provider_configurations.get(item.provider)
    if provider_configuration is None:
        return None, ({"message": f"provider '{item.provider}' not found"}, 404)

    provider_schema = provider_configuration.provider.provider_credential_schema
    secret_variables = provider_configuration.extract_secret_variables(
        provider_schema.credential_form_schemas if provider_schema else []
    )

    stmt = select(ProviderCredential).where(
        ProviderCredential.id == item.credential_id,
        ProviderCredential.tenant_id == tenant_id,
        ProviderCredential.provider_name.in_(provider_configuration._get_provider_names()),
    )
    credential = session.execute(stmt).scalar_one_or_none()

    if credential is None or not credential.encrypted_config:
        return None, ({"message": f"credential '{item.credential_id}' not found"}, 404)

    try:
        values = json.loads(credential.encrypted_config)
    except JSONDecodeError:
        return None, ({"message": f"credential '{item.credential_id}' has invalid config"}, 400)
    if not isinstance(values, dict):
        return None, ({"message": f"credential '{item.credential_id}' has invalid config"}, 400)

    decrypt = decrypt_token or encrypter.decrypt_token
    for key in secret_variables:
        value = values.get(key)
        if value is None:
            continue
        try:
            values[key] = decrypt(tenant_id=tenant_id, token=value)
        except Exception as exc:
            logger.warning(
                "failed to resolve runtime model credential",
                extra={
                    "credential_id": item.credential_id,
                    "provider": item.provider,
                    "tenant_id": tenant_id,
                    "error": type(exc).__name__,
                },
            )
            return None, ({"message": f"credential '{item.credential_id}' decrypt failed"}, 400)

    return values, None


def _resolve_tool(
    session: Session,
    tenant_id: str,
    item: InnerRuntimeCredentialResolveItem,
    *,
    load_builtin_tool_provider: BuiltinToolProviderResolver | None = None,
    provider_encrypter_factory: _ProviderEncrypterFactory | None = None,
) -> tuple[dict[str, Any] | None, ResolveError | None]:
    provider_loader = load_builtin_tool_provider or ToolManager.get_builtin_provider
    try:
        provider_controller = provider_loader(item.provider, tenant_id)
    except Exception as exc:
        logger.warning(
            "failed to load runtime tool provider",
            extra={"provider": item.provider, "tenant_id": tenant_id, "error": type(exc).__name__},
        )
        return None, ({"message": f"tool provider '{item.provider}' not found"}, 404)

    stmt = select(BuiltinToolProvider).where(
        BuiltinToolProvider.id == item.credential_id,
        BuiltinToolProvider.provider == item.provider,
        BuiltinToolProvider.tenant_id == tenant_id,
    )
    builtin_provider = session.execute(stmt).scalar_one_or_none()

    if builtin_provider is None:
        return None, ({"message": f"credential '{item.credential_id}' not found"}, 404)

    encrypter_factory = provider_encrypter_factory or create_provider_encrypter
    try:
        # Tool credentials are stored as a single encrypted dict; the secret
        # fields are decided by the schema bound to this credential type.
        provider_encrypter, _ = encrypter_factory(
            tenant_id=tenant_id,
            config=[
                schema.to_basic_provider_config()
                for schema in provider_controller.get_credentials_schema_by_type(builtin_provider.credential_type)
            ],
            cache=ToolProviderCredentialsCache(
                tenant_id=tenant_id, provider=item.provider, credential_id=builtin_provider.id
            ),
        )
        values = dict(provider_encrypter.decrypt(builtin_provider.credentials))
    except Exception as exc:
        logger.warning(
            "failed to resolve runtime tool credential",
            extra={
                "credential_id": item.credential_id,
                "provider": item.provider,
                "tenant_id": tenant_id,
                "error": type(exc).__name__,
            },
        )
        return None, ({"message": f"credential '{item.credential_id}' decrypt failed"}, 400)

    return values, None


def _resolve_api(
    session: Session,
    tenant_id: str,
    item: InnerRuntimeCredentialResolveItem,
    *,
    load_api_tool_provider: ApiToolProviderResolver | None = None,
    decrypt_token: _TokenDecryptor | None = None,
) -> tuple[dict[str, Any] | None, str | None, ResolveError | None]:
    """Resolve a matching tenant/provider pair from one row, omitting unset auth options.

    Return the tool definitions and auth together or an error without partial credentials.
    """
    invalid: ResolveError = ({"message": "Invalid API tool configuration", "cause": "api_credential_invalid"}, 400)
    try:
        provider_id = UUID(item.provider)
    except ValueError:
        return None, None, invalid
    if item.credential_id != str(provider_id) or item.provider != item.credential_id:
        return None, None, invalid

    loader = load_api_tool_provider or default_load_api_tool_provider
    api_provider = loader(session, tenant_id, item.credential_id)
    if api_provider is None:
        return (
            None,
            None,
            ({"message": f"api provider {item.provider} not found", "cause": "api_provider_not_found"}, 404),
        )

    if not api_provider.tools_str.strip():
        return None, None, invalid
    try:
        raw_credentials = json.loads(api_provider.credentials_str)
    except JSONDecodeError:
        return None, None, invalid
    if not isinstance(raw_credentials, dict):
        return None, None, invalid

    auth_type = raw_credentials.get("auth_type")
    if auth_type == "none":
        return {"auth_type": "none"}, api_provider.tools_str, None
    fields: tuple[str, ...]
    if auth_type in _API_AUTH_HEADER_TYPES:
        fields = ("api_key_header", "api_key_header_prefix")
        prefix = raw_credentials.get("api_key_header_prefix", "")
        if prefix and prefix not in _API_AUTH_HEADER_PREFIXES:
            return None, None, invalid
    elif auth_type == "api_key_query":
        fields = ("api_key_query_param",)
    else:
        return None, None, invalid

    values = {key: raw_credentials[key] for key in fields if raw_credentials.get(key) is not None}
    raw_key = raw_credentials.get("api_key_value")
    if not isinstance(raw_key, str) or not all(isinstance(value, str) for value in values.values()):
        return None, None, invalid
    values["auth_type"] = auth_type
    decrypt = decrypt_token or encrypter.decrypt_token
    try:
        values["api_key_value"] = decrypt(tenant_id=tenant_id, token=raw_key) if raw_key else ""
    except Exception as exc:
        logger.warning(
            "failed to resolve runtime api tool credential",
            extra={
                "credential_id": item.credential_id,
                "provider": item.provider,
                "tenant_id": tenant_id,
                "error": type(exc).__name__,
            },
        )
        return None, None, invalid
    return values, api_provider.tools_str, None
