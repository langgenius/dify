import logging
from datetime import datetime, timedelta
from enum import StrEnum
from functools import cache
from typing import Final, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from pydantic import (
    AliasChoices,
    Field,
    HttpUrl,
    NegativeInt,
    NonNegativeInt,
    PositiveFloat,
    PositiveInt,
    computed_field,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings

from .external_agents import ExternalAgentsConfig
from .hosted_service import HostedServiceConfig

logger = logging.getLogger(__name__)

DEFAULT_OAUTH_TTL_DAYS: Final = 14
MIN_OAUTH_TTL_DAYS: Final = 1
MAX_OAUTH_TTL_DAYS: Final = 365
DEFAULT_OAUTH_REFRESH_TOKEN_IDLE_DAYS: Final = 30
MIN_OAUTH_REFRESH_TOKEN_IDLE_DAYS: Final = 1
MAX_OAUTH_REFRESH_TOKEN_IDLE_DAYS: Final = 365


def _clamp_days(name: str, value: object, *, default: int, minimum: int, maximum: int) -> int:
    # Clamp and warn instead of failing startup, so deployments with a bad value keep booting.
    try:
        days = int(str(value))
    except ValueError:
        logger.warning("%s=%r is not an int; falling back to %d", name, value, default)
        return default
    clamped = min(max(days, minimum), maximum)
    if clamped != days:
        logger.warning("%s=%d outside %d-%d; clamping to %d", name, days, minimum, maximum, clamped)
    return clamped


@cache
def _timezone_names_by_casefold() -> dict[str, str]:
    """Return a cached case-insensitive index of available IANA timezone names.

    The index is built only after a direct ``ZoneInfo`` lookup fails. Every
    returned value remains a key accepted by the current runtime's timezone
    database.
    """
    return {timezone_name.casefold(): timezone_name for timezone_name in available_timezones()}


class SecurityConfig(BaseSettings):
    """
    Security-related configurations for the application
    """

    SECRET_KEY: str = Field(
        description="Secret key for session cookie signing and account-bound personal access token verification. "
        "Leave empty to let Dify generate a persistent key in the storage directory, "
        "or set a strong value via the `SECRET_KEY` environment variable.",
        default="",
    )

    RESET_PASSWORD_TOKEN_EXPIRY_MINUTES: PositiveInt = Field(
        description="Duration in minutes for which a password reset token remains valid",
        default=5,
    )

    EMAIL_REGISTER_TOKEN_EXPIRY_MINUTES: PositiveInt = Field(
        description="Duration in minutes for which a email register token remains valid",
        default=5,
    )

    CHANGE_EMAIL_TOKEN_EXPIRY_MINUTES: PositiveInt = Field(
        description="Duration in minutes for which a change email token remains valid",
        default=5,
    )

    OWNER_TRANSFER_TOKEN_EXPIRY_MINUTES: PositiveInt = Field(
        description="Duration in minutes for which a owner transfer token remains valid",
        default=5,
    )

    WEB_FORM_SUBMIT_RATE_LIMIT_MAX_ATTEMPTS: PositiveInt = Field(
        description="Maximum number of web form submissions allowed per IP within the rate limit window",
        default=30,
    )

    WEB_FORM_SUBMIT_RATE_LIMIT_WINDOW_SECONDS: PositiveInt = Field(
        description="Time window in seconds for web form submission rate limiting",
        default=60,
    )

    LOGIN_DISABLED: bool = Field(
        description="Whether to disable login checks",
        default=False,
    )

    ADMIN_API_KEY_ENABLE: bool = Field(
        description="Whether to enable admin api key for authentication",
        default=False,
    )

    ADMIN_API_KEY: str | None = Field(
        description="admin api key for authentication",
        default=None,
    )

    PASSWORD_PEPPER: str = Field(
        description="Server-side secret mixed into account password hashes. "
        "Leave empty to keep the legacy unpeppered hashing. "
        "Use a high-entropy random value, e.g. `openssl rand -base64 32`. "
        "WARNING: setting, changing, or removing this value changes every password hash, "
        "so existing passwords will no longer verify. Do not change it casually.",
        default="",
    )


class AppExecutionConfig(BaseSettings):
    """
    Configuration parameters for application execution
    """

    APP_MAX_EXECUTION_TIME: PositiveInt = Field(
        description="Maximum allowed execution time for the application in seconds",
        default=3600,
    )
    APP_DEFAULT_ACTIVE_REQUESTS: NonNegativeInt = Field(
        description="Default number of concurrent active requests per app (0 for unlimited)",
        default=0,
    )
    APP_MAX_ACTIVE_REQUESTS: NonNegativeInt = Field(
        description="Maximum number of concurrent active requests per app (0 for unlimited)",
        default=0,
    )

    HUMAN_INPUT_GLOBAL_TIMEOUT_SECONDS: PositiveInt = Field(
        description="Maximum seconds a workflow run can stay paused waiting for human input before global timeout.",
        default=int(timedelta(days=7).total_seconds()),
        ge=1,
    )


class CodeExecutionSandboxConfig(BaseSettings):
    """
    Configuration for the code execution sandbox environment
    """

    CODE_EXECUTION_ENDPOINT: HttpUrl = Field(
        description="URL endpoint for the code execution service",
        default=HttpUrl("http://sandbox:8194"),
    )

    CODE_EXECUTION_API_KEY: str = Field(
        description="API key for accessing the code execution service",
        default="dify-sandbox",
    )

    CODE_EXECUTION_CONNECT_TIMEOUT: float | None = Field(
        description="Connection timeout in seconds for code execution requests",
        default=10.0,
    )

    CODE_EXECUTION_READ_TIMEOUT: float | None = Field(
        description="Read timeout in seconds for code execution requests",
        default=60.0,
    )

    CODE_EXECUTION_WRITE_TIMEOUT: float | None = Field(
        description="Write timeout in seconds for code execution request",
        default=10.0,
    )

    CODE_EXECUTION_POOL_MAX_CONNECTIONS: PositiveInt = Field(
        description="Maximum number of concurrent connections for the code execution HTTP client",
        default=100,
    )

    CODE_EXECUTION_POOL_MAX_KEEPALIVE_CONNECTIONS: PositiveInt = Field(
        description="Maximum number of persistent keep-alive connections for the code execution HTTP client",
        default=20,
    )

    CODE_EXECUTION_POOL_KEEPALIVE_EXPIRY: PositiveFloat | None = Field(
        description="Keep-alive expiry in seconds for idle connections (set to None to disable)",
        default=5.0,
    )

    CODE_MAX_NUMBER: PositiveInt = Field(
        description="Maximum allowed numeric value in code execution",
        default=9223372036854775807,
    )

    CODE_MIN_NUMBER: NegativeInt = Field(
        description="Minimum allowed numeric value in code execution",
        default=-9223372036854775807,
    )

    CODE_MAX_DEPTH: PositiveInt = Field(
        description="Maximum allowed depth for nested structures in code execution",
        default=5,
    )

    CODE_MAX_PRECISION: PositiveInt = Field(
        description="Maximum number of decimal places for floating-point numbers in code execution",
        default=20,
    )

    CODE_MAX_STRING_LENGTH: PositiveInt = Field(
        description="Maximum allowed length for strings in code execution",
        default=400_000,
    )

    CODE_MAX_STRING_ARRAY_LENGTH: PositiveInt = Field(
        description="Maximum allowed length for string arrays in code execution",
        default=30,
    )

    CODE_MAX_OBJECT_ARRAY_LENGTH: PositiveInt = Field(
        description="Maximum allowed length for object arrays in code execution",
        default=30,
    )

    CODE_MAX_NUMBER_ARRAY_LENGTH: PositiveInt = Field(
        description="Maximum allowed length for numeric arrays in code execution",
        default=1000,
    )

    CODE_EXECUTION_SSL_VERIFY: bool = Field(
        description="Enable or disable SSL verification for code execution requests",
        default=True,
    )


class TriggerConfig(BaseSettings):
    """
    Configuration for trigger
    """

    WEBHOOK_REQUEST_BODY_MAX_SIZE: PositiveInt = Field(
        description="Maximum allowed size for webhook request bodies in bytes",
        default=10485760,
    )


class PluginConfig(BaseSettings):
    """
    Plugin configs
    """

    PLUGIN_DAEMON_URL: HttpUrl = Field(
        description="Plugin API URL",
        default=HttpUrl("http://localhost:5002"),
    )

    PLUGIN_DAEMON_KEY: str = Field(
        description="Plugin API key",
        default="plugin-api-key",
    )

    PLUGIN_DAEMON_TIMEOUT: PositiveFloat | None = Field(
        description="Timeout in seconds for requests to the plugin daemon (set to None to disable)",
        default=600.0,
    )

    INNER_API_KEY_FOR_PLUGIN: str = Field(description="Inner api key for plugin", default="inner-api-key")

    PLUGIN_REMOTE_INSTALL_HOST: str = Field(
        description="Plugin Remote Install Host",
        default="localhost",
    )

    PLUGIN_REMOTE_INSTALL_PORT: PositiveInt = Field(
        description="Plugin Remote Install Port",
        default=5003,
    )

    PLUGIN_MAX_PACKAGE_SIZE: PositiveInt = Field(
        description="Maximum allowed size for plugin packages in bytes",
        default=15728640,
    )

    PLUGIN_MAX_BUNDLE_SIZE: PositiveInt = Field(
        description="Maximum allowed size for plugin bundles in bytes",
        default=15728640 * 12,
    )

    PLUGIN_MODEL_SCHEMA_CACHE_TTL: PositiveInt = Field(
        description="TTL in seconds for caching plugin model schemas in Redis",
        default=60 * 60,
    )

    PLUGIN_MODEL_PROVIDERS_CACHE_ENABLED: bool = Field(
        description="Whether tenant plugin model providers are cached in Redis. Disable when plugins are installed "
        "by a system other than this one, which cannot invalidate the cache when a tenant's plugins change.",
        default=True,
    )

    PLUGIN_MODEL_PROVIDERS_CACHE_TTL: PositiveInt = Field(
        description="TTL in seconds for caching tenant plugin model providers in Redis",
        default=60 * 60 * 24,
    )

    PLUGIN_MAX_FILE_SIZE: PositiveInt = Field(
        description="Maximum allowed size (bytes) for plugin-generated files",
        default=50 * 1024 * 1024,
    )

    NEW_USER_DEFAULT_PLUGIN_IDS: str = Field(
        description="Comma-separated marketplace plugin IDs whose latest versions are installed for new users",
        default="",
    )

    @field_validator("PLUGIN_REMOTE_INSTALL_PORT", mode="before")
    @classmethod
    def _reject_host_port_shaped_plugin_remote_install_port(cls, v):
        """Reject ``host:port``-shaped values with an actionable hint.

        ``EXPOSE_PLUGIN_DEBUGGING_PORT`` is overloaded: it feeds both the
        plugin_daemon ``ports:`` mapping (where ``127.0.0.1:5003`` is valid
        compose syntax) and this integer app setting advertised in the console.
        Without this guard a loopback bind spec crashloops the api container
        with an opaque ``int_parsing`` traceback. See issue #39323.
        """
        if isinstance(v, str) and ":" in v.strip():
            raise ValueError(
                "PLUGIN_REMOTE_INSTALL_PORT must be a bare port number, got "
                f"{v!r}. A 'host:port' value usually means "
                "EXPOSE_PLUGIN_DEBUGGING_PORT was set to a compose publish spec "
                "like '127.0.0.1:5003'; bind loopback via a "
                "docker-compose.override.yaml instead of overloading this var."
            )
        return v

    @property
    def NEW_USER_DEFAULT_PLUGIN_ID_LIST(self) -> list[str]:
        return [item.strip() for item in self.NEW_USER_DEFAULT_PLUGIN_IDS.split(",") if item.strip()]

    NEW_USER_DEFAULT_MODELS: str = Field(
        description=("Comma-separated default models for new users in 'model_type:provider:model' format"),
        default="",
    )

    @property
    def NEW_USER_DEFAULT_MODEL_LIST(self) -> list[tuple[str, str, str]]:
        default_models: list[tuple[str, str, str]] = []
        configured_model_types: set[str] = set()

        for item in self.NEW_USER_DEFAULT_MODELS.split(","):
            if not item.strip():
                continue

            parts = tuple(part.strip() for part in item.split(":", 2))
            if len(parts) != 3 or not all(parts):
                raise ValueError("NEW_USER_DEFAULT_MODELS entries must use 'model_type:provider:model' format")

            model_type, provider, model = parts
            if model_type in configured_model_types:
                raise ValueError(f"NEW_USER_DEFAULT_MODELS contains duplicate model type: {model_type}")

            configured_model_types.add(model_type)
            default_models.append((model_type, provider, model))

        return default_models


class MarketplaceConfig(BaseSettings):
    """
    Configuration for marketplace
    """

    MARKETPLACE_ENABLED: bool = Field(
        description="Enable or disable marketplace",
        default=True,
    )

    MARKETPLACE_API_URL: HttpUrl = Field(
        description="Marketplace API URL",
        default=HttpUrl("https://marketplace.dify.ai"),
    )


class CreatorsPlatformConfig(BaseSettings):
    """
    Configuration for Creators Platform integration
    """

    CREATORS_PLATFORM_FEATURES_ENABLED: bool = Field(
        description="Enable or disable Creators Platform features",
        default=True,
    )

    CREATORS_PLATFORM_API_URL: HttpUrl = Field(
        description="Creators Platform API URL",
        default=HttpUrl("https://creators.dify.ai"),
    )

    CREATORS_PLATFORM_OAUTH_CLIENT_ID: str = Field(
        description="OAuth client ID for Creators Platform integration",
        default="",
    )


class EndpointConfig(BaseSettings):
    """
    Configuration for various application endpoints and URLs
    """

    CONSOLE_API_URL: str = Field(
        description="Base URL for the console API,"
        "used for login authentication callback or notion integration callbacks",
        default="",
    )

    CONSOLE_WEB_URL: str = Field(
        description="Base URL for the console web interface,used for frontend references and CORS configuration",
        default="",
    )

    SERVICE_API_URL: str = Field(
        description="Base URL for the service API, displayed to users for API access",
        default="",
    )

    APP_WEB_URL: str = Field(
        description="Base URL for the web application, used for frontend references",
        default="",
    )

    ENDPOINT_URL_TEMPLATE: str = Field(
        description="Template url for endpoint plugin", default="http://localhost:5002/e/{hook_id}"
    )

    TRIGGER_URL: str = Field(description="Template url for triggers", default="http://localhost:5001")

    BILLING_API_URL: str = Field(
        description="Internal billing and SaaS API base URL, including the API version path; Cloud edition only. "
        "Only services.billing_client may read it",
        default="",
    )

    BILLING_API_SECRET_KEY: str = Field(
        description="Shared secret sent to the billing and SaaS APIs. Only services.billing_client may read it",
        default="",
    )

    BILLING_QUOTA_API_URL: str = Field(
        description="Optional billing API base URL for quota requests; falls back to BILLING_API_URL. "
        "Only services.billing_client may read it",
        default="",
    )

    NETWORK_ACCESS_API_URL: str = Field(
        description="Optional internal SaaS API base URL for network access policy requests; "
        "falls back to BILLING_API_URL",
        default="",
    )

    NETWORK_ACCESS_TRUSTED_PROXY_CIDRS: str = Field(
        description="Comma-separated trusted proxy CIDRs for network-access current-IP previews. "
        "Only verified socket peers may supply X-Forwarded-For; empty disables Cloud IP previews. "
        "Match the Gateway trust boundary and sanitize or append the client IP at the edge.",
        default="",
    )


class FileAccessConfig(BaseSettings):
    """
    Configuration for file access and handling
    """

    FILES_URL: str = Field(
        description="Base URL for file preview or download,"
        " used for frontend display and multi-model inputs"
        "Url is signed and has expiration time.",
        validation_alias=AliasChoices("FILES_URL", "CONSOLE_API_URL"),
        alias_priority=1,
        default="",
    )

    INTERNAL_FILES_URL: str = Field(
        description="Internal base URL for file access within Docker network,"
        " used for plugin daemon and internal service communication."
        " Explicit INTERNAL_FILES_URL takes precedence; otherwise SERVER_CONSOLE_API_URL is used,"
        " then FILES_URL.",
        validation_alias=AliasChoices("INTERNAL_FILES_URL", "SERVER_CONSOLE_API_URL"),
        alias_priority=1,
        default="",
    )

    FILES_ACCESS_TIMEOUT: int = Field(
        description="Expiration time in seconds for file access URLs",
        default=300,
    )


class FileUploadConfig(BaseSettings):
    """
    Configuration for file upload limitations
    """

    UPLOAD_FILE_SIZE_LIMIT: NonNegativeInt = Field(
        description="Maximum allowed file size for uploads in megabytes",
        default=15,
    )

    KNOWLEDGE_UPLOAD_FILE_SIZE_LIMIT_FOR_PAID_PLAN: NonNegativeInt = Field(
        description="Maximum allowed file size for knowledge uploads on paid cloud plans in megabytes",
        default=15,
    )

    UPLOAD_FILE_BATCH_LIMIT: NonNegativeInt = Field(
        description="Maximum number of files allowed in a single upload batch",
        default=5,
    )

    UPLOAD_IMAGE_FILE_SIZE_LIMIT: NonNegativeInt = Field(
        description="Maximum allowed image file size for uploads in megabytes",
        default=10,
    )

    UPLOAD_VIDEO_FILE_SIZE_LIMIT: NonNegativeInt = Field(
        description="video file size limit in Megabytes for uploading files",
        default=100,
    )

    UPLOAD_AUDIO_FILE_SIZE_LIMIT: NonNegativeInt = Field(
        description="audio file size limit in Megabytes for uploading files",
        default=50,
    )

    UPLOAD_SKILL_FILE_SIZE_LIMIT: NonNegativeInt = Field(
        description="Maximum allowed Skill package size for uploads in megabytes",
        default=50,
    )

    SKILL_PACKAGE_MAX_UNCOMPRESSED_BYTES: PositiveInt = Field(
        description="Maximum total uncompressed size of a Skill package in bytes",
        default=200 * 1024 * 1024,
    )

    SKILL_PACKAGE_MAX_ENTRIES: PositiveInt = Field(
        description="Maximum number of entries in a Skill package",
        default=5000,
    )

    SKILL_PACKAGE_MAX_SKILL_MD_BYTES: PositiveInt = Field(
        description="Maximum allowed SKILL.md size in bytes",
        default=1 * 1024 * 1024,
    )

    AGENT_PACKAGE_MAX_BYTES: PositiveInt = Field(
        description="Maximum allowed Agent package size in bytes",
        default=512 * 1024 * 1024,
    )

    AGENT_PACKAGE_MAX_MANIFEST_BYTES: PositiveInt = Field(
        description="Maximum allowed size of each Agent package YAML document in bytes",
        default=5 * 1024 * 1024,
    )

    AGENT_PACKAGE_MAX_ENTRIES: PositiveInt = Field(
        description="Maximum number of entries in an Agent package",
        default=5000,
    )

    APP_PACKAGE_MAX_WORKFLOW_TOOLS: PositiveInt = Field(
        description="Maximum number of Workflow Tool workflows bundled into one App package",
        default=20,
    )

    BATCH_UPLOAD_LIMIT: NonNegativeInt = Field(
        description="Maximum number of files allowed in a batch upload operation",
        default=20,
    )

    WORKFLOW_FILE_UPLOAD_LIMIT: PositiveInt = Field(
        description="Maximum number of files allowed in a workflow upload operation",
        default=10,
    )

    IMAGE_FILE_BATCH_LIMIT: PositiveInt = Field(
        description="Maximum number of files allowed in a image batch upload operation",
        default=10,
    )

    SINGLE_CHUNK_ATTACHMENT_LIMIT: PositiveInt = Field(
        description="Maximum number of files allowed in a single chunk attachment",
        default=10,
    )

    ATTACHMENT_IMAGE_FILE_SIZE_LIMIT: NonNegativeInt = Field(
        description="Maximum allowed image file size for attachments in megabytes",
        default=2,
    )

    ATTACHMENT_IMAGE_DOWNLOAD_TIMEOUT: NonNegativeInt = Field(
        description="Timeout for downloading image attachments in seconds",
        default=60,
    )

    # Annotation Import Security Configurations
    ANNOTATION_IMPORT_FILE_SIZE_LIMIT: NonNegativeInt = Field(
        description="Maximum allowed CSV file size for annotation import in megabytes",
        default=2,
    )

    ANNOTATION_IMPORT_MAX_RECORDS: PositiveInt = Field(
        description="Maximum number of annotation records allowed in a single import",
        default=10000,
    )

    ANNOTATION_IMPORT_MIN_RECORDS: PositiveInt = Field(
        description="Minimum number of annotation records required in a single import",
        default=1,
    )

    ANNOTATION_IMPORT_RATE_LIMIT_PER_MINUTE: PositiveInt = Field(
        description="Maximum number of annotation import requests per minute per tenant",
        default=5,
    )

    ANNOTATION_IMPORT_RATE_LIMIT_PER_HOUR: PositiveInt = Field(
        description="Maximum number of annotation import requests per hour per tenant",
        default=20,
    )

    ANNOTATION_IMPORT_MAX_CONCURRENT: PositiveInt = Field(
        description="Maximum number of concurrent annotation import tasks per tenant",
        default=2,
    )

    inner_upload_file_extension_blacklist: str = Field(
        description=(
            "Comma-separated list of file extensions that are blocked from upload. "
            "Extensions should be lowercase without dots (e.g., 'exe,bat,sh,dll'). "
            "Empty by default to allow all file types."
        ),
        validation_alias=AliasChoices("UPLOAD_FILE_EXTENSION_BLACKLIST"),
        default="",
    )

    @computed_field  # type: ignore[misc]
    @property
    def UPLOAD_FILE_EXTENSION_BLACKLIST(self) -> set[str]:
        """
        Parse and return the blacklist as a set of lowercase extensions.
        Returns an empty set if no blacklist is configured.
        """
        if not self.inner_upload_file_extension_blacklist:
            return set()
        return {
            ext.strip().lower().strip(".")
            for ext in self.inner_upload_file_extension_blacklist.split(",")
            if ext.strip()
        }


class HttpConfig(BaseSettings):
    """
    HTTP-related configurations for the application
    """

    COOKIE_DOMAIN: str = Field(
        description="Explicit cookie domain for console/service cookies when sharing across subdomains",
        default="",
    )

    API_COMPRESSION_ENABLED: bool = Field(
        description="Enable or disable gzip compression for HTTP responses",
        default=False,
    )

    inner_console_cors_allow_origins: str = Field(
        description="Comma-separated list of allowed origins for CORS in the console",
        validation_alias=AliasChoices("CONSOLE_CORS_ALLOW_ORIGINS", "CONSOLE_WEB_URL"),
        default="",
    )

    @computed_field
    def CONSOLE_CORS_ALLOW_ORIGINS(self) -> list[str]:
        return self.inner_console_cors_allow_origins.split(",")

    WEBSOCKET_MAX_HTTP_BUFFER_SIZE: PositiveInt = Field(
        description=(
            "Maximum Socket.IO / Engine.IO HTTP buffer size in bytes. "
            "Large workflow collaboration payloads (sync_request graph snapshots) "
            "exceed the Engine.IO default of 1 MiB and get rejected, which "
            "disconnects the editor WebSocket. Default is 10 MiB."
        ),
        default=10 * 1024 * 1024,
    )

    inner_web_api_cors_allow_origins: str = Field(
        description="",
        validation_alias=AliasChoices("WEB_API_CORS_ALLOW_ORIGINS"),
        default="*",
    )

    @computed_field
    def WEB_API_CORS_ALLOW_ORIGINS(self) -> list[str]:
        return self.inner_web_api_cors_allow_origins.split(",")

    OPENAPI_ENABLED: bool = Field(
        description=(
            "Enable the /openapi/v1/* endpoint group used by difyctl and other "
            "programmatic clients. Enabled by default; set to false to disable."
        ),
        validation_alias=AliasChoices("OPENAPI_ENABLED"),
        default=True,
    )

    KNOWLEDGE_AGENT_ACCESS_ENABLED: bool = Field(
        description=(
            "Let members connect personal agents (Claude Code, Codex, any MCP client) to Agent Knowledge "
            "Bases over MCP at /openapi/v1/mcp/knowledge (also /mcp/knowledge), with OAuth sign-in or personal "
            "tokens. Independent of OPENAPI_ENABLED, but off while Agent Knowledge Base (KNOWLEDGE_FS_ENABLED) is off; "
            "workspace admins can still turn it off per workspace."
        ),
        validation_alias=AliasChoices("KNOWLEDGE_AGENT_ACCESS_ENABLED"),
        default=True,
    )

    inner_openapi_cors_allow_origins: str = Field(
        description=(
            "Comma-separated allowlist for /openapi/v1/* CORS. "
            "Default empty = same-origin only. Browser-cookie routes within "
            "the group reject cross-origin OPTIONS regardless of this list."
        ),
        validation_alias=AliasChoices("OPENAPI_CORS_ALLOW_ORIGINS"),
        default="",
    )

    @computed_field
    @property
    def OPENAPI_CORS_ALLOW_ORIGINS(self) -> list[str]:
        return [o for o in self.inner_openapi_cors_allow_origins.split(",") if o]

    inner_openapi_known_client_ids: str = Field(
        description=(
            "Comma-separated client_id values accepted at "
            "POST /openapi/v1/oauth/device/code. New CLIs / SDKs added here "
            "without code changes. Unknown client_id returns 400 unsupported_client."
        ),
        validation_alias=AliasChoices("OPENAPI_KNOWN_CLIENT_IDS"),
        default="difyctl",
    )

    @computed_field  # type: ignore[misc]
    @property
    def OPENAPI_KNOWN_CLIENT_IDS(self) -> frozenset[str]:
        return frozenset(c for c in self.inner_openapi_known_client_ids.split(",") if c)

    HTTP_REQUEST_MAX_CONNECT_TIMEOUT: int = Field(
        ge=1, description="Maximum connection timeout in seconds for HTTP requests", default=10
    )

    HTTP_REQUEST_MAX_READ_TIMEOUT: int = Field(
        ge=1, description="Maximum read timeout in seconds for HTTP requests", default=600
    )

    HTTP_REQUEST_MAX_WRITE_TIMEOUT: int = Field(
        ge=1, description="Maximum write timeout in seconds for HTTP requests", default=600
    )

    HTTP_REQUEST_NODE_MAX_BINARY_SIZE: PositiveInt = Field(
        description="Maximum allowed size in bytes for binary data in HTTP requests",
        default=10 * 1024 * 1024,
    )

    HTTP_REQUEST_NODE_MAX_TEXT_SIZE: PositiveInt = Field(
        description="Maximum allowed size in bytes for text data in HTTP requests",
        default=1 * 1024 * 1024,
    )

    HTTP_REQUEST_NODE_SSL_VERIFY: bool = Field(
        description="Enable or disable SSL verification for HTTP requests",
        default=True,
    )

    SSRF_DEFAULT_MAX_RETRIES: PositiveInt = Field(
        description="Maximum number of retries for network requests (SSRF)",
        default=3,
    )

    SSRF_PROXY_ALL_URL: str | None = Field(
        description="Proxy URL for HTTP or HTTPS requests to prevent Server-Side Request Forgery (SSRF)",
        default=None,
    )

    SSRF_PROXY_HTTP_URL: str | None = Field(
        description="Proxy URL for HTTP requests to prevent Server-Side Request Forgery (SSRF)",
        default=None,
    )

    SSRF_PROXY_HTTPS_URL: str | None = Field(
        description="Proxy URL for HTTPS requests to prevent Server-Side Request Forgery (SSRF)",
        default=None,
    )

    SSRF_DEFAULT_TIME_OUT: PositiveFloat = Field(
        description="The default timeout period used for network requests (SSRF)",
        default=5,
    )

    SSRF_DEFAULT_CONNECT_TIME_OUT: PositiveFloat = Field(
        description="The default connect timeout period used for network requests (SSRF)",
        default=5,
    )

    SSRF_DEFAULT_READ_TIME_OUT: PositiveFloat = Field(
        description="The default read timeout period used for network requests (SSRF)",
        default=5,
    )

    SSRF_DEFAULT_WRITE_TIME_OUT: PositiveFloat = Field(
        description="The default write timeout period used for network requests (SSRF)",
        default=5,
    )

    SSRF_POOL_MAX_CONNECTIONS: PositiveInt = Field(
        description="Maximum number of concurrent connections for the SSRF HTTP client",
        default=100,
    )

    SSRF_POOL_MAX_KEEPALIVE_CONNECTIONS: PositiveInt = Field(
        description="Maximum number of persistent keep-alive connections for the SSRF HTTP client",
        default=20,
    )

    SSRF_POOL_KEEPALIVE_EXPIRY: PositiveFloat | None = Field(
        description="Keep-alive expiry in seconds for idle SSRF connections (set to None to disable)",
        default=5.0,
    )

    RESPECT_XFORWARD_HEADERS_ENABLED: bool = Field(
        description="Enable handling of X-Forwarded-For, X-Forwarded-Proto, and X-Forwarded-Port headers"
        " when the app is behind a single trusted reverse proxy. Restrict API access to trusted callers"
        " and have the proxy overwrite X-Forwarded-For with the verified client IP.",
        default=False,
    )


class InnerAPIConfig(BaseSettings):
    """
    Configuration for internal API functionality
    """

    INNER_API: bool = Field(
        description="Enable or disable the internal API",
        default=False,
    )

    INNER_API_KEY: str | None = Field(
        description="API key for accessing the internal API",
        default=None,
    )
    APP_RUNNER_RESUME_ENDPOINT: str | None = Field(
        default=None, description="Trusted Application gRPC host:port for direct approval resumes after commit"
    )
    APP_RUNNER_ENDPOINT: str | None = Field(
        default=None, description="Stable Application gRPC host:port for CE invocation, stop and replay"
    )
    APP_RUNNER_AUDIT_PERCENT: int = Field(
        default=0, ge=0, le=100, description="Percentage of workflow runs sampled for RPC timing logs."
    )
    APP_RUNNER_DNS_DISCOVERY: bool = Field(
        default=False, description="Balance shared Runner RPCs across the Ready addresses of a headless Service."
    )
    APP_RUNNER_ALLOW_INSECURE_CHANNEL: bool = Field(
        default=False,
        description="Allow plaintext gRPC to APP_RUNNER_ENDPOINT on trusted private container networks",
    )
    KMS_ENDPOINT: str | None = Field(
        default=None,
        description="Base URL of Dify KMS service (e.g. http://kms:8443) for run-scoped JWT signing and JWKS",
    )
    KMS_ISSUER: str = Field(
        default="dify-kms",
        description="Expected JWT issuer (iss) for Dify KMS tokens",
    )
    KMS_ROLE_ID: str | None = Field(
        default=None,
        description="AppRole role_id for authenticating to Dify KMS (overridden by KMS_APPROLE_FILE if set)",
    )
    KMS_SECRET_ID: str | None = Field(
        default=None,
        description="AppRole secret_id for authenticating to Dify KMS (overridden by KMS_APPROLE_FILE if set)",
    )
    KMS_APPROLE_FILE: str | None = Field(
        default=None,
        description="Path to tmpfs JSON file written by kms-init containing role_id and secret_id",
    )
    KMS_K8S_TOKEN_FILE: str | None = Field(
        default=None,
        description="Path to Kubernetes Projected ServiceAccount Token file (e.g. /var/run/secrets/dify-kms/token) for /v1/auth/k8s/login",
    )
    KMS_TLS_CA: str | None = Field(
        default=None,
        description="Optional PEM CA bundle path for verifying TLS connections to Dify KMS",
    )
    KMS_RUN_TOKEN_TTL_SECONDS: PositiveInt = Field(
        default=900,
        le=3600,
        description="TTL in seconds for run-scoped ES256 RunTokens issued by Dify KMS",
    )
    KMS_JWKS_CACHE_TTL_SECONDS: PositiveInt = Field(
        default=60,
        le=3600,
        description="Local JWKS cache TTL in seconds for RuntimeHost token verification",
    )
    KMS_AUTH_MODE: Literal["legacy", "dual", "enforce"] = Field(
        default="enforce",
        description="Authentication mode for app_runtime run-scoped RPCs: legacy, dual, or enforce",
    )


class LoggingConfig(BaseSettings):
    """
    Configuration for application logging
    """

    LOG_LEVEL: str = Field(
        description="Logging level, default to INFO. Set to ERROR for production environments.",
        default="INFO",
    )

    LOG_OUTPUT_FORMAT: Literal["text", "json"] = Field(
        description="Log output format: 'text' for human-readable, 'json' for structured JSON logs.",
        default="text",
    )

    LOG_FILE: str | None = Field(
        description="File path for log output.",
        default=None,
    )

    LOG_FILE_MAX_SIZE: PositiveInt = Field(
        description="Maximum file size for file rotation retention, the unit is megabytes (MB)",
        default=20,
    )

    LOG_FILE_BACKUP_COUNT: PositiveInt = Field(
        description="Maximum file backup count file rotation retention",
        default=5,
    )

    LOG_FORMAT: str = Field(
        description="Format string for log messages",
        default=(
            "%(asctime)s.%(msecs)03d %(levelname)s [%(threadName)s] "
            "[%(filename)s:%(lineno)d] %(trace_id)s - %(message)s"
        ),
    )

    LOG_DATEFORMAT: str | None = Field(
        description="Date format string for log timestamps",
        default=None,
    )

    LOG_TZ: str | None = Field(
        description="Timezone for log timestamps (e.g., 'America/New_York')",
        default="UTC",
    )

    @field_validator("LOG_TZ")
    @classmethod
    def validate_log_timezone(cls, timezone_name: str | None) -> str | None:
        """Validate and normalize the logging timezone at the configuration boundary.

        ``None`` and the legacy empty string remain unchanged. A name accepted
        directly by ``ZoneInfo`` is returned verbatim, including valid aliases.
        A case-only mismatch is normalized to an available IANA key. Any other
        non-empty value raises a validation error and is never replaced by UTC.
        """
        if not timezone_name:
            return timezone_name

        try:
            ZoneInfo(timezone_name)
        except (OSError, ValueError, ZoneInfoNotFoundError):
            canonical_name = _timezone_names_by_casefold().get(timezone_name.casefold())
            if canonical_name is None:
                raise ValueError(f"LOG_TZ must be a valid IANA timezone name, got {timezone_name!r}") from None
            return canonical_name

        return timezone_name


class ModelLoadBalanceConfig(BaseSettings):
    """
    Configuration for model load balancing and token counting
    """

    MODEL_LB_ENABLED: bool = Field(
        description="Enable or disable load balancing for models",
        default=False,
    )

    PLUGIN_BASED_TOKEN_COUNTING_ENABLED: bool = Field(
        description="Enable or disable plugin based token counting. If disabled, token counting will return 0.",
        default=False,
    )


class UpdateConfig(BaseSettings):
    """
    Configuration for application update checks
    """

    CHECK_UPDATE_URL: str = Field(
        description="URL to check for application updates",
        default="https://updates.dify.ai",
    )


class CommunityTelemetryConfig(BaseSettings):
    """
    Configuration for anonymous self-hosted community telemetry.
    """

    DISABLE_TELEMETRY: bool = Field(
        description="Disable anonymous community telemetry",
        default=False,
    )
    DO_NOT_TRACK: bool = Field(
        description="Respect the standard do-not-track opt-out signal for telemetry",
        default=False,
    )
    TELEMETRY_ENDPOINT: str = Field(
        description="Endpoint for anonymous community telemetry events",
        default="https://otel.dify.ai/v1/events",
    )
    TELEMETRY_FALLBACK_ENDPOINT: str = Field(
        description="Fallback endpoint for anonymous community telemetry events",
        default="https://otel.dify.cn/v1/events",
    )
    TELEMETRY_TIMEOUT_SECONDS: PositiveInt = Field(
        description="HTTP timeout in seconds for anonymous community telemetry requests",
        default=3,
    )
    TELEMETRY_HEARTBEAT_INTERVAL_MINUTES: PositiveInt = Field(
        description="Celery beat interval in minutes for checking whether heartbeat telemetry is due",
        default=30,
    )
    CI: bool = Field(
        description="Whether the process is running in CI; telemetry is skipped when true",
        default=False,
    )


class WorkflowVariableTruncationConfig(BaseSettings):
    WORKFLOW_VARIABLE_TRUNCATION_MAX_SIZE: PositiveInt = Field(
        # 1000 KiB
        1024_000,
        description="Maximum size for variable to trigger final truncation.",
    )
    WORKFLOW_VARIABLE_TRUNCATION_STRING_LENGTH: PositiveInt = Field(
        100000,
        description="maximum length for string to trigger truncation, measure in number of characters",
    )
    WORKFLOW_VARIABLE_TRUNCATION_ARRAY_LENGTH: PositiveInt = Field(
        1000,
        description="maximum length for array to trigger truncation.",
    )


class WorkflowConfig(BaseSettings):
    """
    Configuration for workflow execution
    """

    AGENT_V2_ACTION_LOG_MAX_BYTES: PositiveInt = Field(
        description="Maximum stored, ASCII-escaped JSON bytes of tool history per Agent V2 node, including retries",
        default=256 * 1024,
    )

    AGENT_V2_ACTION_LOG_MAX_COUNT: PositiveInt = Field(
        description="Maximum saved tool calls per Agent V2 node, including retries",
        default=100,
    )

    WORKFLOW_MAX_EXECUTION_STEPS: PositiveInt = Field(
        description="Maximum number of steps allowed in a single workflow execution",
        default=500,
    )

    WORKFLOW_GENERATOR_NODE_BUILDER_MAX_WORKERS: PositiveInt = Field(
        description="Maximum concurrent node-builder LLM calls per workflow generation request",
        default=6,
    )

    WORKFLOW_MAX_EXECUTION_TIME: PositiveInt = Field(
        description="Maximum execution time in seconds for a single workflow",
        default=3600,
    )

    WORKFLOW_CALL_MAX_DEPTH: PositiveInt = Field(
        description="Maximum allowed depth for nested workflow calls",
        default=5,
    )

    MAX_VARIABLE_SIZE: PositiveInt = Field(
        description="Maximum size in bytes for a single variable in workflows. Default to 200 KB.",
        default=200 * 1024,
    )

    TEMPLATE_TRANSFORM_MAX_LENGTH: PositiveInt = Field(
        description="Maximum number of characters allowed in Template Transform node output",
        default=400_000,
    )

    # Engine Worker Pool Configuration
    GRAPH_ENGINE_MAX_WORKERS: PositiveInt = Field(
        description="Number of workers per Engine instance",
        default=10,
    )

    WORKFLOW_POINT_AND_TALK_ENABLED: bool = Field(
        description="Expose Workflow and Chatflow Point and Talk canvas editing (console routes + UI flag).",
        default=True,
    )


class WorkflowNodeExecutionConfig(BaseSettings):
    """
    Configuration for workflow node execution
    """

    MAX_SUBMIT_COUNT: PositiveInt = Field(
        description="Maximum number of submitted thread count in a ThreadPool for parallel node execution",
        default=100,
    )

    WORKFLOW_NODE_EXECUTION_STORAGE: str = Field(
        default="rdbms",
        description="Storage backend for WorkflowNodeExecution. Options: 'rdbms', 'hybrid'",
    )


class RepositoryConfig(BaseSettings):
    """
    Configuration for repository implementations
    """

    CORE_WORKFLOW_EXECUTION_REPOSITORY: str = Field(
        description="Repository implementation for WorkflowExecution. Options: "
        "'core.repositories.sqlalchemy_workflow_execution_repository.SQLAlchemyWorkflowExecutionRepository' (default), "
        "'core.repositories.celery_workflow_execution_repository.CeleryWorkflowExecutionRepository'",
        default="core.repositories.sqlalchemy_workflow_execution_repository.SQLAlchemyWorkflowExecutionRepository",
    )

    CORE_WORKFLOW_NODE_EXECUTION_REPOSITORY: str = Field(
        description="Repository implementation for WorkflowNodeExecution. Options: "
        "'core.repositories.sqlalchemy_workflow_node_execution_repository."
        "SQLAlchemyWorkflowNodeExecutionRepository' (default), "
        "'core.repositories.celery_workflow_node_execution_repository."
        "CeleryWorkflowNodeExecutionRepository'",
        default="core.repositories.sqlalchemy_workflow_node_execution_repository.SQLAlchemyWorkflowNodeExecutionRepository",
    )

    API_WORKFLOW_NODE_EXECUTION_REPOSITORY: str = Field(
        description="Service-layer repository implementation for WorkflowNodeExecutionModel operations. "
        "Specify as a module path",
        default="repositories.sqlalchemy_api_workflow_node_execution_repository.DifyAPISQLAlchemyWorkflowNodeExecutionRepository",
    )

    API_WORKFLOW_RUN_REPOSITORY: str = Field(
        description="Service-layer repository implementation for WorkflowRun operations. Specify as a module path",
        default="repositories.sqlalchemy_api_workflow_run_repository.DifyAPISQLAlchemyWorkflowRunRepository",
    )


class AuthConfig(BaseSettings):
    """
    Configuration for authentication and OAuth
    """

    CONSOLE_END_USER_AUTH_ENABLED: bool = Field(
        default=False,
        description="Expose EndUser authentication configuration for workflow tool nodes in Console. "
        "Controls frontend feature entry points only; does not control WebApp login, "
        "Guest personal Connections, or runtime authorization.",
    )

    END_USER_AUTH_ALLOW_ANONYMOUS: bool = Field(
        default=False,
        description="Allow Guest identities to manage and use personal Connections. Does not control Web App entry. "
        "Defaults to true in Community and false in "
        "Cloud/Enterprise when unset; explicit deployment settings take precedence.",
    )

    WEBAPP_ACCOUNT_PASSPORT_ENABLED: bool = Field(
        default=False,
        description="Enable End User login mode and explicit Account Passport exchange for Web Apps. "
        "When unset, defaults to true in Cloud and false "
        "in other editions; an explicit value overrides the edition default. Enable only after every API instance "
        "supports it. Disabling issuance does not revoke existing Passports.",
    )

    OAUTH_REDIRECT_PATH: str = Field(
        description="Redirect path for OAuth authentication callbacks",
        default="/console/api/oauth/authorize",
    )

    GITHUB_CLIENT_ID: str | None = Field(
        description="GitHub OAuth client ID",
        default=None,
    )

    GITHUB_CLIENT_SECRET: str | None = Field(
        description="GitHub OAuth client secret",
        default=None,
    )

    GOOGLE_CLIENT_ID: str | None = Field(
        description="Google OAuth client ID",
        default=None,
    )

    GOOGLE_CLIENT_SECRET: str | None = Field(
        description="Google OAuth client secret",
        default=None,
    )

    ACCESS_TOKEN_EXPIRE_MINUTES: PositiveInt = Field(
        description="Expiration time for access tokens in minutes",
        default=60,
    )

    REFRESH_TOKEN_EXPIRE_DAYS: PositiveFloat = Field(
        description="Expiration time for refresh tokens in days",
        default=30,
    )

    LOGIN_LOCKOUT_DURATION: PositiveInt = Field(
        description="Time (in seconds) a user must wait before retrying login after exceeding the rate limit.",
        default=86400,
    )

    FORGOT_PASSWORD_LOCKOUT_DURATION: PositiveInt = Field(
        description="Time (in seconds) a user must wait before retrying password reset after exceeding the rate limit.",
        default=86400,
    )

    CHANGE_EMAIL_LOCKOUT_DURATION: PositiveInt = Field(
        description="Time (in seconds) a user must wait before retrying change email after exceeding the rate limit.",
        default=86400,
    )

    OWNER_TRANSFER_LOCKOUT_DURATION: PositiveInt = Field(
        description="Time (in seconds) a user must wait before retrying owner transfer after exceeding the rate limit.",
        default=86400,
    )

    EMAIL_REGISTER_LOCKOUT_DURATION: PositiveInt = Field(
        description="Time (in seconds) a user must wait before retrying email register after exceeding the rate limit.",
        default=86400,
    )

    ENABLE_OAUTH_BEARER: bool = Field(
        description="Enable OAuth bearer authentication (device-flow + Service API /v1/* bearer middleware).",
        default=True,
    )

    OAUTH_TTL_DAYS: int = Field(
        description="Lifetime in days of the OAuth bearer tokens the device flow issues (difyctl login). "
        f"Values outside {MIN_OAUTH_TTL_DAYS}-{MAX_OAUTH_TTL_DAYS} are clamped; a non-integer falls back "
        "to the default.",
        ge=MIN_OAUTH_TTL_DAYS,
        le=MAX_OAUTH_TTL_DAYS,
        default=DEFAULT_OAUTH_TTL_DAYS,
    )

    @field_validator("OAUTH_TTL_DAYS", mode="before")
    @classmethod
    def _clamp_oauth_ttl_days(cls, v: object) -> int:
        return _clamp_days(
            "OAUTH_TTL_DAYS", v, default=DEFAULT_OAUTH_TTL_DAYS, minimum=MIN_OAUTH_TTL_DAYS, maximum=MAX_OAUTH_TTL_DAYS
        )

    OAUTH_REFRESH_TOKEN_IDLE_DAYS: int = Field(
        description="Days an MCP client's sign-in lasts without use before the client must sign in again. "
        f"Values outside {MIN_OAUTH_REFRESH_TOKEN_IDLE_DAYS}-{MAX_OAUTH_REFRESH_TOKEN_IDLE_DAYS} are clamped; "
        "a non-integer falls back to the default.",
        ge=MIN_OAUTH_REFRESH_TOKEN_IDLE_DAYS,
        le=MAX_OAUTH_REFRESH_TOKEN_IDLE_DAYS,
        default=DEFAULT_OAUTH_REFRESH_TOKEN_IDLE_DAYS,
    )

    @field_validator("OAUTH_REFRESH_TOKEN_IDLE_DAYS", mode="before")
    @classmethod
    def _clamp_oauth_refresh_token_idle_days(cls, v: object) -> int:
        return _clamp_days(
            "OAUTH_REFRESH_TOKEN_IDLE_DAYS",
            v,
            default=DEFAULT_OAUTH_REFRESH_TOKEN_IDLE_DAYS,
            minimum=MIN_OAUTH_REFRESH_TOKEN_IDLE_DAYS,
            maximum=MAX_OAUTH_REFRESH_TOKEN_IDLE_DAYS,
        )

    OAUTH_DYNAMIC_CLIENT_REGISTRATION_ENABLED: bool = Field(
        description="Let MCP clients register themselves (RFC 7591). When false, registration is refused and "
        "clients that registered earlier cannot start a new sign-in. Existing connections keep working until "
        "they are revoked.",
        default=True,
    )

    inner_oauth_client_metadata_allowed_hosts: str = Field(
        description="Comma-separated host names whose client metadata documents MCP clients may sign in with. "
        "Default empty = any HTTPS host. Existing connections keep working until they are revoked.",
        validation_alias=AliasChoices("OAUTH_CLIENT_METADATA_ALLOWED_HOSTS"),
        default="",
    )

    @computed_field  # type: ignore[misc]
    @property
    def OAUTH_CLIENT_METADATA_ALLOWED_HOSTS(self) -> frozenset[str]:
        hosts = (host.strip().lower() for host in self.inner_oauth_client_metadata_allowed_hosts.split(","))
        return frozenset(host for host in hosts if host)

    OAUTH_CLIENT_REGISTRATION_RATE_LIMIT_PER_IP_PER_HOUR: PositiveInt = Field(
        description="Max MCP client registrations per client address per hour.",
        default=20,
    )

    OAUTH_CLIENT_REGISTRATION_RATE_LIMIT_PER_HOUR: PositiveInt = Field(
        description="Max MCP client registrations per hour for the whole deployment, whatever the address.",
        default=400,
    )

    OPENAPI_RATE_LIMIT_PER_TOKEN: NonNegativeInt = Field(
        description="Per-token rate limit on /openapi/v1/* (requests per minute). "
        "Bucket keyed on sha256(token), shared across api replicas via Redis. "
        "Set to 0 to disable the per-token limit entirely.",
        default=500,
    )

    DEVICE_FLOW_APPROVE_RATE_LIMIT_PER_HOUR: PositiveInt = Field(
        description="Max device-flow approve requests per session per hour on /openapi/oauth/device/approve.",
        default=10,
    )

    DEVICE_FLOW_RATE_LIMIT_PER_IP_PER_HOUR: PositiveInt = Field(
        description="Max device-flow logins started per client address per hour, counting device code requests "
        "and SSO sign-in starts together.",
        default=60,
    )


class ModerationConfig(BaseSettings):
    """
    Configuration for content moderation
    """

    MODERATION_BUFFER_SIZE: PositiveInt = Field(
        description="Characters buffered before streaming moderation checks",
        default=300,
    )

    MODERATION_NON_STREAM_SEGMENT_SIZE: PositiveInt = Field(
        description="Maximum characters per input or non-streaming output moderation segment",
        default=2000,
    )


class ToolConfig(BaseSettings):
    """
    Configuration for tool management
    """

    TOOL_ICON_CACHE_MAX_AGE: PositiveInt = Field(
        description="Maximum age in seconds for caching tool icons",
        default=3600,
    )


class TemplateMode(StrEnum):
    # unsafe mode allows flexible operations in templates, but may cause security vulnerabilities
    UNSAFE = "unsafe"

    # sandbox mode restricts some unsafe operations like accessing __class__.
    # however, it is still not 100% safe, for example, cpu exploitation can happen.
    SANDBOX = "sandbox"

    # templating is disabled
    DISABLED = "disabled"


class MailConfig(BaseSettings):
    """
    Configuration for email services
    """

    MAIL_TEMPLATING_MODE: TemplateMode = Field(
        description="Template mode for email services",
        default=TemplateMode.SANDBOX,
    )

    MAIL_TEMPLATING_TIMEOUT: int = Field(
        description="""
        Timeout for email templating in seconds. Used to prevent infinite loops in malicious templates.
        Only available in sandbox mode.""",
        default=3,
    )

    MAIL_TYPE: str | None = Field(
        description="Email service provider type ('smtp' or 'resend' or 'sendGrid), default to None.",
        default=None,
    )

    MAIL_DEFAULT_SEND_FROM: str | None = Field(
        description="Default email address to use as the sender",
        default=None,
    )

    RESEND_API_KEY: str | None = Field(
        description="API key for Resend email service",
        default=None,
    )

    RESEND_API_URL: str | None = Field(
        description="API URL for Resend email service",
        default=None,
    )

    SMTP_SERVER: str | None = Field(
        description="SMTP server hostname",
        default=None,
    )

    SMTP_PORT: int | None = Field(
        description="SMTP server port number",
        default=465,
    )

    SMTP_USERNAME: str | None = Field(
        description="Username for SMTP authentication",
        default=None,
    )

    SMTP_PASSWORD: str | None = Field(
        description="Password for SMTP authentication",
        default=None,
    )

    SMTP_USE_TLS: bool = Field(
        description="Enable TLS encryption for SMTP connections",
        default=False,
    )

    SMTP_OPPORTUNISTIC_TLS: bool = Field(
        description="Enable opportunistic TLS for SMTP connections",
        default=False,
    )

    SMTP_LOCAL_HOSTNAME: str | None = Field(
        description="Override the local hostname used in SMTP HELO/EHLO. "
        "Useful behind NAT or when the default hostname causes rejections.",
        default=None,
    )

    EMAIL_SEND_IP_LIMIT_PER_MINUTE: PositiveInt = Field(
        description="Maximum number of emails allowed to be sent from the same IP address in a minute",
        default=50,
    )

    EMAIL_ENABLED_LOCALES: str = Field(
        description=(
            "Comma-separated allowlist of locales enabled for built-in localized emails "
            "(for example: en-US,zh-Hans,ja-JP). "
            "Empty enables all bundled locales; locales outside a non-empty allowlist fall back to en-US."
        ),
        default="",
    )

    SENDGRID_API_KEY: str | None = Field(
        description="API key for SendGrid service",
        default=None,
    )

    @property
    def EMAIL_ENABLED_LOCALE_SET(self) -> frozenset[str]:
        return frozenset(locale.strip() for locale in self.EMAIL_ENABLED_LOCALES.split(",") if locale.strip())


class HomepageConfig(BaseSettings):
    """
    Configuration for homepage feature toggles exposed through system features.
    """

    ENABLE_TRIAL_APP: bool = Field(
        description="Enable trial app",
        default=False,
    )

    ENABLE_EXPLORE_BANNER: bool = Field(
        description="Enable explore banner",
        default=False,
    )

    ENABLE_LEARN_APP: bool = Field(
        description="Enable Learn App",
        default=True,
    )

    ENABLE_STEP_BY_STEP_TOUR: bool = Field(
        description="Enable account-level Step-by-step Tour eligibility checks",
        default=False,
    )

    STEP_BY_STEP_TOUR_ROLLOUT_STARTED_AT: datetime | None = Field(
        description="UTC timestamp after which newly initialized accounts are eligible for Step-by-step Tour",
        default=None,
    )


class RagEtlConfig(BaseSettings):
    """
    Configuration for RAG ETL processes
    """

    # TODO: This config is not only for rag etl, it is also for file upload, we should move it to file upload config
    ETL_TYPE: str = Field(
        description="RAG ETL type ('dify' or 'Unstructured'), default to 'dify'",
        default="dify",
    )

    KEYWORD_DATA_SOURCE_TYPE: str = Field(
        description="Data source type for keyword extraction"
        " ('database' or other supported types), default to 'database'",
        default="database",
    )

    UNSTRUCTURED_API_URL: str | None = Field(
        description="API URL for Unstructured.io service",
        default=None,
    )

    UNSTRUCTURED_API_KEY: str | None = Field(
        description="API key for Unstructured.io service",
        default="",
    )

    SCARF_NO_ANALYTICS: str | None = Field(
        description="This is about whether to disable Scarf analytics in Unstructured library.",
        default="false",
    )


class DataSetConfig(BaseSettings):
    """
    Configuration for dataset management
    """

    DATASET_DESCRIPTION_MAX_LENGTH: PositiveInt = Field(
        description="Maximum number of characters in a knowledge base description",
        default=400,
    )

    PLAN_SANDBOX_CLEAN_DAY_SETTING: PositiveInt = Field(
        description="Interval in days for dataset cleanup operations - plan: sandbox",
        default=30,
    )

    PLAN_PRO_CLEAN_DAY_SETTING: PositiveInt = Field(
        description="Interval in days for dataset cleanup operations - plan: pro and team",
        default=7,
    )

    DATASET_OPERATOR_ENABLED: bool = Field(
        description="Enable or disable dataset operator functionality",
        default=False,
    )

    TIDB_SERVERLESS_NUMBER: PositiveInt = Field(
        description="number of tidb serverless cluster",
        default=500,
    )

    CREATE_TIDB_SERVICE_JOB_ENABLED: bool = Field(
        description="Enable or disable create tidb service job",
        default=False,
    )

    PLAN_SANDBOX_CLEAN_MESSAGE_DAY_SETTING: PositiveInt = Field(
        description="Interval in days for message cleanup operations - plan: sandbox",
        default=30,
    )

    DSL_EXPORT_ENCRYPT_DATASET_ID: bool = Field(
        description="Enable or disable dataset ID encryption when exporting DSL files",
        default=True,
    )

    DATASET_MAX_SEGMENTS_PER_REQUEST: NonNegativeInt = Field(
        description="Maximum number of segments for dataset segments API (0 for unlimited)",
        default=0,
    )


class OpenApiAgentConfig(BaseSettings):
    """Settings for agents that work through /openapi/v1: the MCP endpoint, run jobs and file transfers."""

    OPENAPI_MCP_ENABLED: bool = Field(
        description="Serve the MCP endpoint, POST /openapi/v1/mcp, and file transfers. When false the endpoint "
        "answers 404 and file transfers answer 503.",
        default=True,
    )

    RUN_JOB_TTL_SECONDS: PositiveInt = Field(
        description="How long a run job's state is kept after its last change, in seconds. Waiting on or stopping a "
        "job after that answers job_not_found.",
        default=24 * 60 * 60,
    )

    OPENAPI_MCP_RESULT_MAX_CHARS: PositiveInt = Field(
        description="Characters of one MCP tool result. A longer result is cut there, with a note that says so.",
        default=40_000,
    )

    FILE_TRANSFER_TTL_SECONDS: PositiveInt = Field(
        description="How long a file transfer id can be used in calls, in seconds, before the transfer is deleted.",
        default=1800,
    )

    FILE_TRANSFER_MAX_BYTES: PositiveInt = Field(
        description="Largest file one transfer holds, in bytes. The operation that uses the file applies its own "
        "limit too: for an app's file, UPLOAD_FILE_SIZE_LIMIT and the image, audio and video limits. One upload "
        "request must also fit the reverse proxy's body limit (100 MB in the bundled nginx).",
        default=32 * 1024 * 1024,
    )

    FILE_TRANSFER_MAX_PER_OWNER: PositiveInt = Field(
        description="Live file transfers per owner. Creating one more first deletes the owner's expired "
        "transfers, then its oldest.",
        default=20,
    )

    FILE_TRANSFER_MAX_ACTIVE: PositiveInt = Field(
        description="Max requests that hold file transfer bytes in one API process at the same time. Each holds "
        "one of the worker's SERVER_WORKER_CONNECTIONS (10 by default) and the file in memory, so raise it only "
        "together with that number and the process's memory. At worst one process holds this number x 3 x "
        "FILE_TRANSFER_MAX_BYTES for folders (the zip, its unpacked files and the copy being stored) and x 2 for "
        "single files: about 192 MiB with the defaults. Each of the SERVER_WORKER_AMOUNT processes has its own "
        "slots.",
        default=2,
    )


class SkillConfig(BaseSettings):
    ENABLE_SKILL: bool = Field(
        description="Enable or disable Skill feature entry points",
        default=True,
    )


class WorkspaceConfig(BaseSettings):
    """
    Configuration for workspace management
    """

    INVITE_EXPIRY_HOURS: PositiveInt = Field(
        description="Expiration time in hours for workspace invitation links",
        default=72,
    )


class IndexingConfig(BaseSettings):
    """
    Configuration for indexing operations
    """

    INDEXING_MAX_SEGMENTATION_TOKENS_LENGTH: PositiveInt = Field(
        description="Maximum token length for text segmentation during indexing",
        default=4000,
    )

    CHILD_CHUNKS_PREVIEW_NUMBER: PositiveInt = Field(
        description="Maximum number of child chunks to preview",
        default=50,
    )


class MultiModalTransferConfig(BaseSettings):
    MULTIMODAL_SEND_FORMAT: Literal["base64", "url"] = Field(
        description="Format for sending files in multimodal contexts ('base64' or 'url'), default is base64",
        default="base64",
    )


class OpsTraceConfig(BaseSettings):
    OPS_TRACE_QUEUE: str = Field(
        default="ops_trace_v2",
        pattern=r"^[A-Za-z0-9_.-]+$",
        description="Celery queue for tracing and sandbox metering; isolate new workers during rolling upgrades.",
    )
    OPS_AGENT_TRACE_ENABLED: bool = Field(
        default=False, description="Enable application-scoped Agent tracing collection and delivery."
    )
    OPS_AGENT_TRACE_MAX_SPANS: PositiveInt = Field(
        default=4096, description="Maximum runtime spans per application trace."
    )
    OPS_AGENT_TRACE_MAX_BYTES: PositiveInt = Field(
        default=16777216, description="Maximum runtime payload bytes per application trace."
    )
    OPS_AGENT_TRACE_BATCH_MAX_BYTES: PositiveInt = Field(
        default=2097152, description="Maximum inner tracing request body bytes."
    )
    OPS_AGENT_TRACE_COLLECTION_TIMEOUT: PositiveInt = Field(
        default=180, description="Seconds after terminal execution to wait for final Agent batches."
    )
    OPS_AGENT_TRACE_EXPORT_LEASE_SECONDS: PositiveInt = Field(
        default=120, description="Export lease before unconfirmed delivery becomes uncertain."
    )
    OPS_AGENT_TRACE_MAX_ATTEMPTS: PositiveInt = Field(
        default=8, description="Attempts for known retryable trace export failures."
    )
    OPS_AGENT_TRACE_RETENTION_DAYS: PositiveInt = Field(
        default=7, description="Retention of trace payloads and encrypted destination snapshots."
    )

    OPS_TRACE_EXPORT_MAX_ATTEMPTS: PositiveInt = Field(
        default=6,
        description="Attempts to send one trace to its provider when the provider is temporarily unavailable.",
    )


class CeleryBeatConfig(BaseSettings):
    CELERY_BEAT_SCHEDULER_TIME: int = Field(
        description="Interval in days for Celery Beat scheduler execution, default to 1 day",
        default=1,
    )


class CeleryScheduleTasksConfig(BaseSettings):
    ENABLE_AGENT_CALL_RECOVERY_TASK: bool = Field(
        description="Recover missed Agent Call dispatch and observation after worker loss.",
        default=True,
    )
    ENABLE_LOG_EXPORT_QUEUE_RECOVERY_TASK: bool = Field(
        description="Enable periodic recovery of log exports waiting for worker delivery",
        default=True,
    )
    ENABLE_TRACE_PAYLOAD_SWEEP_TASK: bool = Field(
        description="Enable the daily cleanup of trace payloads that an interrupted delivery left in storage",
        default=True,
    )
    ENABLE_APPLICATION_TRACE_RECONCILE_TASK: bool = Field(
        description="Enable periodic application trace recovery and retention cleanup when Agent tracing is enabled",
        default=True,
    )
    ENABLE_EVALUATION_RUN_RECONCILER: bool = Field(
        description="Enable periodic recovery of running evaluations whose heartbeat lease has expired",
        default=True,
    )
    ENABLE_CONVERSATION_CLEANUP_TASK: bool = Field(
        description="Enable periodic recovery of conversation cleanup and detached retired Workspaces",
        default=True,
    )
    CONVERSATION_CLEANUP_TASK_INTERVAL: PositiveInt = Field(
        description="Conversation cleanup recovery interval in minutes",
        default=5,
    )
    CONVERSATION_CLEANUP_BATCH_SIZE: PositiveInt = Field(
        description="Maximum IDs dispatched per cleanup sweep for each of conversations and detached Workspaces",
        default=100,
    )
    ENABLE_GUEST_CONNECTION_CLEANUP_TASK: bool = Field(
        default=False,
        description="Enable periodic expiration of inactive Guest Connections and delivery of their OAuth revocations.",
    )
    GUEST_CONNECTION_INACTIVITY_DAYS: PositiveInt = Field(
        default=30, le=36500, description="Days of inactivity before a Guest Connection is eligible for cleanup."
    )
    GUEST_CONNECTION_CLEANUP_INTERVAL_MINUTES: PositiveInt = Field(
        default=60, le=1440, description="Minutes between Guest Connection cleanup sweeps."
    )
    GUEST_CONNECTION_CLEANUP_BATCH_SIZE: PositiveInt = Field(
        default=100, le=1000, description="Maximum candidates read per page by a Guest Connection cleanup sweep."
    )
    ENABLE_CLEAN_EMBEDDING_CACHE_TASK: bool = Field(
        description="Enable clean embedding cache task",
        default=False,
    )
    ENABLE_CLEAN_UNUSED_DATASETS_TASK: bool = Field(
        description="Enable clean unused datasets task",
        default=False,
    )
    ENABLE_CREATE_TIDB_SERVERLESS_TASK: bool = Field(
        description="Enable create tidb service job task",
        default=False,
    )
    ENABLE_UPDATE_TIDB_SERVERLESS_STATUS_TASK: bool = Field(
        description="Enable update tidb service job status task",
        default=False,
    )
    ENABLE_CLEAN_MESSAGES: bool = Field(
        description="Enable clean messages task",
        default=False,
    )
    ENABLE_WORKFLOW_RUN_CLEANUP_TASK: bool = Field(
        description="Enable scheduled workflow run cleanup task",
        default=False,
    )
    ENABLE_CLEAN_OAUTH_ACCESS_TOKENS_TASK: bool = Field(
        description="Enable scheduled cleanup of revoked/expired OAuth access-token rows past retention.",
        default=True,
    )
    OAUTH_ACCESS_TOKEN_RETENTION_DAYS: PositiveInt = Field(
        description="Days to retain revoked OAuth access-token rows before deletion.",
        default=30,
    )
    ENABLE_MAIL_CLEAN_DOCUMENT_NOTIFY_TASK: bool = Field(
        description="Enable mail clean document notify task",
        default=False,
    )
    ENABLE_DATASETS_QUEUE_MONITOR: bool = Field(
        description="Enable queue monitor task",
        default=False,
    )
    ENABLE_HUMAN_INPUT_TIMEOUT_TASK: bool = Field(
        description="Enable human input timeout check task",
        default=True,
    )
    HUMAN_INPUT_TIMEOUT_TASK_INTERVAL: PositiveInt = Field(
        description="Human input timeout check interval in minutes",
        default=1,
    )
    ENABLE_CHECK_UPGRADABLE_PLUGIN_TASK: bool = Field(
        description="Enable check upgradable plugin task",
        default=True,
    )
    ENABLE_WORKFLOW_SCHEDULE_POLLER_TASK: bool = Field(
        description="Enable workflow schedule poller task",
        default=True,
    )
    WORKFLOW_SCHEDULE_POLLER_INTERVAL: int = Field(
        description="Workflow schedule poller interval in minutes",
        default=1,
    )
    WORKFLOW_SCHEDULE_POLLER_BATCH_SIZE: int = Field(
        description="Maximum number of schedules to process in each poll batch",
        default=100,
    )
    WORKFLOW_SCHEDULE_MAX_DISPATCH_PER_TICK: int = Field(
        description="Maximum schedules to dispatch per tick (0=unlimited, circuit breaker)",
        default=0,
    )

    # API token last_used_at batch update
    ENABLE_API_TOKEN_LAST_USED_UPDATE_TASK: bool = Field(
        description="Enable periodic batch update of API token last_used_at timestamps",
        default=True,
    )
    API_TOKEN_LAST_USED_UPDATE_INTERVAL: int = Field(
        description="Interval in minutes for batch updating API token last_used_at (default 30)",
        default=30,
    )

    # Trigger provider refresh (simple version)
    ENABLE_TRIGGER_PROVIDER_REFRESH_TASK: bool = Field(
        description="Enable trigger provider refresh poller",
        default=True,
    )
    TRIGGER_PROVIDER_REFRESH_INTERVAL: int = Field(
        description="Trigger provider refresh poller interval in minutes",
        default=1,
    )
    TRIGGER_PROVIDER_REFRESH_BATCH_SIZE: int = Field(
        description="Max trigger subscriptions to process per tick",
        default=200,
    )
    TRIGGER_PROVIDER_CREDENTIAL_THRESHOLD_SECONDS: int = Field(
        description="Proactive credential refresh threshold in seconds",
        default=60 * 60,
    )
    TRIGGER_PROVIDER_SUBSCRIPTION_THRESHOLD_SECONDS: int = Field(
        description="Proactive subscription refresh threshold in seconds",
        default=60 * 60,
    )


class PositionConfig(BaseSettings):
    POSITION_PROVIDER_PINS: str = Field(
        description="Comma-separated list of pinned model providers",
        default="",
    )

    POSITION_PROVIDER_INCLUDES: str = Field(
        description="Comma-separated list of included model providers",
        default="",
    )

    POSITION_PROVIDER_EXCLUDES: str = Field(
        description="Comma-separated list of excluded model providers",
        default="",
    )

    POSITION_TOOL_PINS: str = Field(
        description="Comma-separated list of pinned tools",
        default="",
    )

    POSITION_TOOL_INCLUDES: str = Field(
        description="Comma-separated list of included tools",
        default="",
    )

    POSITION_TOOL_EXCLUDES: str = Field(
        description="Comma-separated list of excluded tools",
        default="",
    )

    @property
    def POSITION_PROVIDER_PINS_LIST(self) -> list[str]:
        return [item.strip() for item in self.POSITION_PROVIDER_PINS.split(",") if item.strip() != ""]

    @property
    def POSITION_PROVIDER_INCLUDES_SET(self) -> set[str]:
        return {item.strip() for item in self.POSITION_PROVIDER_INCLUDES.split(",") if item.strip() != ""}

    @property
    def POSITION_PROVIDER_EXCLUDES_SET(self) -> set[str]:
        return {item.strip() for item in self.POSITION_PROVIDER_EXCLUDES.split(",") if item.strip() != ""}

    @property
    def POSITION_TOOL_PINS_LIST(self) -> list[str]:
        return [item.strip() for item in self.POSITION_TOOL_PINS.split(",") if item.strip() != ""]

    @property
    def POSITION_TOOL_INCLUDES_SET(self) -> set[str]:
        return {item.strip() for item in self.POSITION_TOOL_INCLUDES.split(",") if item.strip() != ""}

    @property
    def POSITION_TOOL_EXCLUDES_SET(self) -> set[str]:
        return {item.strip() for item in self.POSITION_TOOL_EXCLUDES.split(",") if item.strip() != ""}


class CollaborationConfig(BaseSettings):
    ENABLE_COLLABORATION_MODE: bool = Field(
        description="Whether to enable collaboration mode features across the workspace",
        default=True,
    )


class LoginConfig(BaseSettings):
    ENABLE_EMAIL_CODE_LOGIN: bool = Field(
        description="whether to enable email code login",
        default=False,
    )
    ENABLE_EMAIL_PASSWORD_LOGIN: bool = Field(
        description="whether to enable email password login",
        default=True,
    )
    ENABLE_SOCIAL_OAUTH_LOGIN: bool = Field(
        description="whether to enable github/google oauth login",
        default=False,
    )
    EMAIL_CODE_LOGIN_TOKEN_EXPIRY_MINUTES: PositiveInt = Field(
        description="expiry time in minutes for email code login token",
        default=5,
    )
    EMAIL_CODE_LOGIN_MAX_ATTEMPTS: PositiveInt = Field(
        description="maximum number of verification attempts for an email code login challenge",
        default=5,
    )
    ALLOW_REGISTER: bool = Field(
        description="whether to enable register",
        default=False,
    )
    ALLOW_CREATE_WORKSPACE: bool = Field(
        description="whether to enable create workspace",
        default=False,
    )


class AccountConfig(BaseSettings):
    ENABLE_CHANGE_EMAIL: bool = Field(
        description="whether users can change their email address",
        default=True,
    )

    ACCOUNT_DELETION_TOKEN_EXPIRY_MINUTES: PositiveInt = Field(
        description="Duration in minutes for which a account deletion token remains valid",
        default=5,
    )

    EDUCATION_ENABLED: bool = Field(
        description="whether to enable education identity (CLOUD deployments only)",
        default=False,
    )


class WorkflowLogConfig(BaseSettings):
    WORKFLOW_LOG_CLEANUP_ENABLED: bool = Field(default=False, description="Enable workflow run log cleanup")
    WORKFLOW_LOG_RETENTION_DAYS: int = Field(default=30, description="Retention days for workflow run logs")
    WORKFLOW_LOG_CLEANUP_BATCH_SIZE: int = Field(
        default=100, description="Batch size for workflow run log cleanup operations"
    )
    WORKFLOW_LOG_CLEANUP_SPECIFIC_WORKFLOW_IDS: str = Field(
        default="", description="Comma-separated list of workflow IDs to clean logs for"
    )


class SwaggerUIConfig(BaseSettings):
    SWAGGER_UI_ENABLED: bool = Field(
        description="Whether to enable Swagger UI in api module",
        default=True,
    )

    SWAGGER_UI_PATH: str = Field(
        description="Swagger UI page path in api module",
        default="/swagger-ui.html",
    )


class TenantIsolatedTaskQueueConfig(BaseSettings):
    TENANT_ISOLATED_TASK_CONCURRENCY: int = Field(
        description="Number of tasks allowed to be delivered concurrently from isolated queue per tenant",
        default=1,
    )


class SandboxExpiredRecordsCleanConfig(BaseSettings):
    SANDBOX_EXPIRED_RECORDS_CLEAN_GRACEFUL_PERIOD: NonNegativeInt = Field(
        description="Graceful period in days for sandbox records clean after subscription expiration",
        default=21,
    )
    SANDBOX_EXPIRED_RECORDS_CLEAN_BATCH_SIZE: PositiveInt = Field(
        description="Maximum number of records to process in each batch",
        default=1000,
    )
    SANDBOX_EXPIRED_RECORDS_CLEAN_BATCH_MAX_INTERVAL: PositiveInt = Field(
        description="Maximum interval in milliseconds between batches",
        default=200,
    )
    SANDBOX_EXPIRED_RECORDS_RETENTION_DAYS: PositiveInt = Field(
        description="Retention days for sandbox expired workflow_run records and message records",
        default=30,
    )
    SANDBOX_EXPIRED_RECORDS_CLEAN_TASK_LOCK_TTL: PositiveInt = Field(
        description="Lock TTL for sandbox expired records clean task in seconds",
        default=90000,
    )


class EvaluationConfig(BaseSettings):
    """Deployment availability and runtime settings for Evaluation."""

    ENABLE_EVALUATION: bool = Field(
        description="Enable Evaluation on deployments and workspaces that support it.",
        default=False,
    )
    EVALUATION_MAX_CONCURRENT_RUNS: PositiveInt = Field(
        description="Maximum active evaluation runs per tenant.",
        default=3,
    )
    EVALUATION_MAX_DATASET_ROWS: PositiveInt = Field(
        description="Maximum number of rows in an evaluation dataset.",
        default=500,
    )
    EVALUATION_RUN_HEARTBEAT_INTERVAL: PositiveInt = Field(
        description="Interval in seconds between evaluation run heartbeat renewals.",
        default=30,
    )
    EVALUATION_RUN_LEASE_TIMEOUT: PositiveInt = Field(
        description="Maximum seconds without an evaluation run heartbeat before recovery.",
        default=180,
    )
    EVALUATION_RUN_MAX_RETRIES: NonNegativeInt = Field(
        description="Maximum retries after an evaluation task fails with a retryable error.",
        default=3,
    )
    EVALUATION_RUN_RETRY_DELAY: PositiveInt = Field(
        description="Base delay in seconds for exponential evaluation task retries.",
        default=30,
    )
    EVALUATION_MAX_PARALLEL_TARGETS: PositiveInt = Field(
        description="Maximum target executions performed in parallel by one evaluation task.",
        default=5,
    )
    EVALUATION_APP_CONCURRENCY_WAIT_TIMEOUT: PositiveInt = Field(
        description="Maximum seconds an evaluation row waits for an app concurrency slot.",
        default=300,
    )

    @model_validator(mode="after")
    def validate_heartbeat_lease(self) -> "EvaluationConfig":
        if self.EVALUATION_RUN_HEARTBEAT_INTERVAL >= self.EVALUATION_RUN_LEASE_TIMEOUT:
            raise ValueError("Evaluation heartbeat interval must be shorter than the lease timeout")
        return self


class FeatureConfig(
    ExternalAgentsConfig,
    # place the configs in alphabet order
    AppExecutionConfig,
    AuthConfig,  # Changed from OAuthConfig to AuthConfig
    CodeExecutionSandboxConfig,
    CreatorsPlatformConfig,
    TriggerConfig,
    PluginConfig,
    MarketplaceConfig,
    DataSetConfig,
    EndpointConfig,
    EvaluationConfig,
    FileAccessConfig,
    FileUploadConfig,
    HomepageConfig,
    HttpConfig,
    InnerAPIConfig,
    IndexingConfig,
    LoggingConfig,
    MailConfig,
    ModelLoadBalanceConfig,
    ModerationConfig,
    MultiModalTransferConfig,
    OpenApiAgentConfig,
    OpsTraceConfig,
    PositionConfig,
    RagEtlConfig,
    RepositoryConfig,
    SandboxExpiredRecordsCleanConfig,
    SecurityConfig,
    SkillConfig,
    TenantIsolatedTaskQueueConfig,
    ToolConfig,
    UpdateConfig,
    CommunityTelemetryConfig,
    WorkflowConfig,
    WorkflowNodeExecutionConfig,
    WorkspaceConfig,
    CollaborationConfig,
    LoginConfig,
    AccountConfig,
    SwaggerUIConfig,
    # hosted services config
    HostedServiceConfig,
    CeleryBeatConfig,
    CeleryScheduleTasksConfig,
    WorkflowLogConfig,
    WorkflowVariableTruncationConfig,
):
    pass
