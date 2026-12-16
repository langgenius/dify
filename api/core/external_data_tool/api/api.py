from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol, TypedDict, override

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from core.db.session_factory import session_factory
from core.extension.api_based_extension_requestor import APIBasedExtensionRequestor
from core.external_data_tool.base import ExternalDataTool
from core.helper import encrypter
from models.api_based_extension import APIBasedExtension, APIBasedExtensionPoint


@dataclass(frozen=True, slots=True)
class _ExtensionCredentials:
    """Immutable API extension connection details extracted from a closed DB session."""

    api_endpoint: str
    api_key: str


class _ParsedApiToolConfig(BaseModel):
    """Parsed configuration payload for ApiExternalDataTool."""

    api_based_extension_id: str | None = None


class _TokenDecryptor(Protocol):
    def __call__(self, tenant_id: str, token: str) -> str: ...


class _ExtensionRequestor(Protocol):
    def request(self, point: APIBasedExtensionPoint, params: dict[str, Any]) -> Mapping[str, Any]: ...


class _RequestorFactory(Protocol):
    def __call__(self, api_endpoint: str, api_key: str) -> _ExtensionRequestor: ...


def _load_api_based_extension(
    tenant_id: str,
    api_based_extension_id: str,
    *,
    session_maker: sessionmaker[Session],
) -> _ExtensionCredentials | None:
    """Load tenant-scoped API extension credentials in a short-lived session.

    Precondition: ``session_maker`` is bound to the application database and ``tenant_id`` /
    ``api_based_extension_id`` identify the workspace and requested extension.
    Postcondition: the lookup session is closed before returning. Returns ``_ExtensionCredentials``
    when a matching row exists for ``tenant_id``, or ``None`` otherwise. No database state is modified.
    """
    stmt = select(APIBasedExtension).where(
        APIBasedExtension.tenant_id == tenant_id,
        APIBasedExtension.id == api_based_extension_id,
    )
    with session_maker() as session:
        api_based_extension = session.scalar(stmt)
        if api_based_extension is None:
            return None
        return _ExtensionCredentials(
            api_endpoint=api_based_extension.api_endpoint,
            api_key=api_based_extension.api_key,
        )


class ApiToolConfig(TypedDict, total=False):
    """Expected config shape for ApiExternalDataTool."""

    api_based_extension_id: str


class ApiExternalDataTool(ExternalDataTool):
    """
    The api external data tool.
    """

    name: str = "api"
    """the unique name of external data tool"""

    def __init__(
        self,
        tenant_id: str,
        app_id: str,
        variable: str,
        config: ApiToolConfig | Mapping[str, Any] | None = None,
        *,
        session_maker: sessionmaker[Session] | None = None,
        token_decryptor: _TokenDecryptor | None = None,
        requestor_factory: _RequestorFactory | None = None,
    ) -> None:
        super().__init__(tenant_id, app_id, variable, dict(config) if config is not None else None)
        self._session_maker = session_maker
        self._token_decryptor = token_decryptor
        self._requestor_factory = requestor_factory

    @classmethod
    @override
    def validate_config(
        cls,
        tenant_id: str,
        config: Mapping[str, Any],
        *,
        session_maker: sessionmaker[Session] | None = None,
    ) -> None:
        """Validate the incoming form config data against tenant-owned API extensions.

        Precondition: ``session_maker`` (or the configured process-wide ``session_factory``) is
        bound to the application database and ``config`` is a mapping of tool fields.
        Postcondition: returns ``None`` only when ``api_based_extension_id`` exists for ``tenant_id``;
        otherwise raises ``ValueError``. Any opened database session is closed before returning or raising.
        """
        parsed_config = _ParsedApiToolConfig.model_validate(config)
        if not parsed_config.api_based_extension_id:
            raise ValueError("api_based_extension_id is required")

        maker = session_maker or session_factory.get_session_maker()
        if (
            _load_api_based_extension(
                tenant_id=tenant_id,
                api_based_extension_id=parsed_config.api_based_extension_id,
                session_maker=maker,
            )
            is None
        ):
            raise ValueError("api_based_extension_id is invalid")

    @override
    def query(self, inputs: Mapping[str, Any], query: str | None = None) -> str:
        """Query the external data tool via its configured API-based extension.

        Precondition: ``self.config`` contains a non-null ``api_based_extension_id`` belonging to
        ``self.tenant_id`` and ``self._session_maker`` (or the configured process-wide ``session_factory``)
        is bound to the application database.
        Postcondition: the lookup database session is closed before token decryption and outbound HTTP
        execution. Returns the string ``result`` from the extension response, or raises ``ValueError``
        (or ``AssertionError`` when ``api_based_extension_id`` is ``None``) without holding an open session.
        """
        if not self.config:
            raise ValueError(f"config is required, config: {self.config}")
        parsed_config = _ParsedApiToolConfig.model_validate(self.config)
        assert parsed_config.api_based_extension_id is not None, "api_based_extension_id is required"

        maker = self._session_maker or session_factory.get_session_maker()
        credentials = _load_api_based_extension(
            tenant_id=self.tenant_id,
            api_based_extension_id=parsed_config.api_based_extension_id,
            session_maker=maker,
        )
        if credentials is None:
            raise ValueError(
                f"[External data tool] API query failed, variable: {self.variable}, "
                "error: api_based_extension_id is invalid"
            )

        # decrypt api_key
        decrypt_token = self._token_decryptor or encrypter.decrypt_token
        api_key = decrypt_token(tenant_id=self.tenant_id, token=credentials.api_key)

        try:
            # request api
            requestor_factory = self._requestor_factory or APIBasedExtensionRequestor
            requestor = requestor_factory(api_endpoint=credentials.api_endpoint, api_key=api_key)
        except Exception as e:
            raise ValueError(f"[External data tool] API query failed, variable: {self.variable}, error: {e}") from e

        response_json = requestor.request(
            point=APIBasedExtensionPoint.APP_EXTERNAL_DATA_TOOL_QUERY,
            params={"app_id": self.app_id, "tool_variable": self.variable, "inputs": inputs, "query": query},
        )

        if "result" not in response_json:
            raise ValueError(
                f"[External data tool] API query failed, variable: {self.variable}, error: result not found in response"
            )

        if not isinstance(response_json["result"], str):
            raise ValueError(
                f"[External data tool] API query failed, variable: {self.variable}, error: result is not string"
            )

        return response_json["result"]
