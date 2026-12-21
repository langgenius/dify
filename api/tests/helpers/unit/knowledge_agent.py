"""Test doubles and flows for knowledge-agent connections, shared by service and controller tests.

The services under test are always the real ones over real repositories and the SQLite schema;
only Redis and the knowledge-base permission port are replaced. Routes read the same services through
the composition root's groups (``world_application_services``).
"""

from __future__ import annotations

import base64
import dataclasses
import hashlib
import json
import secrets
from collections.abc import Callable, Generator, Iterable, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Final, NoReturn, Unpack, override
from urllib.parse import parse_qs, urlsplit

import sqlalchemy as sa
from pydantic import JsonValue
from sqlalchemy.orm import Session, sessionmaker
from typing_extensions import TypedDict

from constants.oauth_bearer import ACCOUNT_ISSUER_SENTINEL, TokenType
from enums.account import TenantAccountRole
from extensions.application_services.authorization_server import (
    AuthorizationServerServices,
    build_authorization_server_services,
)
from extensions.application_services.knowledge_agent import (
    KnowledgeAgentServices,
    build_knowledge_agent_policy,
    build_knowledge_agent_services,
)
from extensions.ext_redis import RedisClientWrapper, redis_client
from libs.datetime_utils import utc_now
from libs.hashing import sha256_hex
from machinery.context import RequestContext
from models.account import Account, AccountStatus, Tenant, TenantAccountJoin
from models.oauth import OAuthAccessToken, OAuthGrant
from repositories.account.repository import SQLAlchemyAccountRepository
from repositories.knowledge_agent.connection_repository import SQLAlchemyKnowledgeAgentConnectionRepository
from repositories.oauth.access_token_repository import SQLAlchemyOAuthAccessTokenRepository
from repositories.oauth.client_repository import SQLAlchemyOAuthClientRepository
from repositories.oauth.device_token_repository import SQLAlchemyOAuthDeviceTokenRepository
from repositories.oauth.grant_repository import SQLAlchemyGrantRepository
from repositories.workspace.workspace_repository import WorkspaceRepository
from services.authorization_server.adapters import RedisAuthorizationCodeStore, RedisRegistrationRateLimit
from services.authorization_server.authorization import AuthorizationServer
from services.authorization_server.clients import ClientRegistry
from services.authorization_server.connections import Connections, PersonalTokenIssuer
from services.authorization_server.contracts import (
    AuthorizationRequest,
    AuthorizationServerSettings,
    AuthorizationUrls,
    AuthorizationUrlSettings,
    BearerVerifier,
    ClientMetadataFetcher,
    Clock,
    ConsentAnswer,
    OAuthTokens,
    Reach,
)
from services.authorization_server.errors import OAuthError
from services.authorization_server.registry import ProtectedResource, ResourceRegistry
from services.authorization_server.verify import TokenVerifier
from services.knowledge_agent.authentication import KnowledgeAgentBearerAuthentication
from services.knowledge_agent.connections import KnowledgeAgentConnectionService
from services.knowledge_agent.contracts import PersonalTokenRequest
from services.knowledge_agent.errors import KnowledgeAgentError
from services.knowledge_agent.oauth import PERSONAL_TOKEN_DEFAULT_DAYS
from services.knowledge_agent.policy import KnowledgeAgentAccessPolicy
from services.knowledge_agent.profile import KNOWLEDGE_ORIGINAL_PATH, KNOWLEDGE_RESOURCE, KnowledgeAgentResourcePolicy
from services.knowledge_fs.authorization import KnowledgeFSServiceApiProfile
from services.knowledge_fs.capability_broker import KnowledgeFSIssuedProductCapability
from services.knowledge_fs.data_facade import KnowledgeFSDataFacade
from services.knowledge_fs.document_detail.adapters import RemoteDocumentDetailGateway
from services.knowledge_fs.document_detail.application import DocumentDetailService
from services.knowledge_fs.document_detail.contracts import DocumentChunkPage, DocumentOutline
from services.knowledge_fs.documents.application import DocumentsService
from services.knowledge_fs.documents.contracts import (
    KnowledgeFSDocumentDisplayStatus,
    LogicalDocument,
    LogicalDocumentPage,
)
from services.knowledge_fs.feature_service import KnowledgeFSFeatures
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.product_dto import (
    KnowledgeFSCatQuery,
    KnowledgeFSCatResponse,
    KnowledgeFSGrepQuery,
    KnowledgeFSGrepResponse,
    KnowledgeFSListQuery,
    KnowledgeFSListResponse,
)
from services.knowledge_fs.product_remote import UnavailableKnowledgeFSProductRemote
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.retrieval_contracts import KnowledgeFSRetrievalTestPayload, KnowledgeFSRetrievalTestResponse
from services.knowledge_fs.tidy.application import TidyService
from services.knowledge_fs.tidy.contracts import TidyFindingFilter, TidyFindingPage, TidySettings, TidySummary
from services.oauth_device_contracts import OAuthDeviceTokenWrite
from services.openapi_resource.profile import OPENAPI_RESOURCE, OpenApiResourcePolicy
from tests.helpers.unit.knowledge_fs_console import RecordingRemote
from tests.helpers.unit.knowledge_fs_space_access import space_grant

URLS = AuthorizationUrls(
    issuer="https://dify.test",
    authorize="https://cloud.dify.test/account/mcp/authorize",
    token="https://dify.test/openapi/v1/oauth/token",
    register="https://dify.test/openapi/v1/oauth/register",
    revocation="https://dify.test/openapi/v1/oauth/revoke",
)
# The deployment's configured public bases, from which ``URLS`` is built.
CONFIGURED_URLS = AuthorizationUrlSettings(service_api_url=URLS.issuer, console_web_url="https://cloud.dify.test")
MCP_URL = URLS.resource_url(KNOWLEDGE_RESOURCE.path)
LEGACY_MCP_URL = URLS.resource_url(KNOWLEDGE_ORIGINAL_PATH)
OPENAPI_URL = URLS.resource_url(OPENAPI_RESOURCE.path)
CALLBACK = "http://127.0.0.1:33418/callback"
SETTINGS = AuthorizationServerSettings(
    refresh_token_ttl=timedelta(days=14),
    client_registration_enabled=True,
    client_metadata_hosts=frozenset(),
    client_registrations_per_ip_per_hour=20,
    client_registrations_per_hour=400,
)


class FakeRedis:
    """The commands the service uses, over a dict; remembers the expiry each key was given.

    Expiry bookkeeping follows Redis: a key that is deleted loses its expiry, ``INCR`` on a
    missing key creates it without one, and ``EXPIRE`` only applies to keys that exist. Time does
    not pass on its own; a test moves it by editing ``expiries`` or calling ``lapse``.
    """

    def __init__(self) -> None:
        self.values: dict[str, str | int] = {}
        self.expiries: dict[str, int] = {}

    def get(self, name: str) -> str | int | None:
        return self.values.get(name)

    def set(self, name: str, value: str, *, ex: int, nx: bool) -> bool | None:
        if nx and name in self.values:
            return None
        self.values[name] = value
        self.expiries[name] = ex
        return True

    def setex(self, name: str, time: int, value: str) -> None:
        self.values[name] = value
        self.expiries[name] = time

    def delete(self, *names: str | bytes) -> int:
        keys = [name.decode() if isinstance(name, bytes) else name for name in names]
        removed = 0
        for key in keys:
            self.expiries.pop(key, None)
            if self.values.pop(key, None) is not None:
                removed += 1
        return removed

    def incr(self, name: str) -> int:
        value = int(self.values.get(name, 0)) + 1
        self.values[name] = value
        return value

    def expire(self, name: str, time: int) -> bool:
        if name not in self.values:
            return False
        self.expiries[name] = time
        return True

    def ttl(self, name: str) -> int:
        """Seconds left; -2 for a missing key and -1 for a key without an expiry, as in Redis."""
        if name not in self.values:
            return -2
        return self.expiries.get(name, -1)

    def lapse(self, name: str) -> None:
        """The key's expiry has passed: Redis drops the key."""
        self.delete(name)


class FakeSpaces:
    """Sharing and per-base switches by base id; records which workspace and member each check ran for.

    ``calls`` lists every lookup in order with the ids it asked about (``None`` for the whole
    workspace), so a test can pin how many lookups an operation costs.
    """

    def __init__(self, readable: Iterable[str], blocked: Iterable[str] = ()) -> None:
        self.readable_ids: set[str] = set(readable)
        self.blocked_ids: set[str] = set(blocked)
        self.checks: set[tuple[str, str | None]] = set()
        self.calls: list[tuple[str, tuple[str, ...] | None]] = []

    def readable(self, *, tenant_id: str, account_id: str, control_space_ids: Iterable[str]) -> set[str]:
        ids = tuple(control_space_ids)
        self.checks.add((tenant_id, account_id))
        self.calls.append(("readable", tuple(sorted(ids))))
        return {space_id for space_id in ids if space_id in self.readable_ids}

    def blocked(self, *, tenant_id: str, control_space_ids: Iterable[str] | None = None) -> set[str]:
        self.checks.add((tenant_id, None))
        if control_space_ids is None:
            self.calls.append(("blocked", None))
            return set(self.blocked_ids)
        ids = tuple(control_space_ids)
        self.calls.append(("blocked", tuple(sorted(ids))))
        return {space_id for space_id in ids if space_id in self.blocked_ids}


class MovableClock:
    """The services' clock: starts now and moves only when a test says so."""

    def __init__(self) -> None:
        self.now = datetime.now(UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, by: timedelta) -> None:
        self.now += by


class DeploymentSwitch:
    """The deployment's agent-connections setting; a test turns it off by clearing ``on``."""

    def __init__(self) -> None:
        self.on: bool = True


class RefusingCapabilityIssuer:
    """The facade's capability issuer in tests that replace its operations: issuing one fails the test."""

    def issue_interactive(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        operation_id: str,
        resource_id: str | None = None,
        trace_id: str | None = None,
    ) -> KnowledgeFSIssuedProductCapability:
        self._refuse(operation_id)

    def issue_namespace_interactive(
        self, *, tenant_id: str, account_id: str, operation_id: str, trace_id: str | None = None
    ) -> KnowledgeFSIssuedProductCapability:
        self._refuse(operation_id)

    def issue_service(
        self,
        *,
        profile: KnowledgeFSServiceApiProfile,
        operation_id: str,
        resource_id: str | None = None,
        trace_id: str | None = None,
    ) -> KnowledgeFSIssuedProductCapability:
        self._refuse(operation_id)

    @staticmethod
    def _refuse(operation_id: str) -> NoReturn:
        raise AssertionError(f"a capability for {operation_id} was not expected")


class _ActorFields(TypedDict):
    tenant_id: str
    account_id: str
    control_space_id: str


class _ActorArgs(_ActorFields, closed=True):
    """The actor keywords accepted alongside an operation's explicit parameters."""


class _RecordedArgs(_ActorFields, total=False, closed=True):
    """The call log retains exactly the keywords supplied to each facade operation."""

    cursor: str | None
    limit: int
    query: str | KnowledgeFSListQuery | KnowledgeFSCatQuery | None
    status: KnowledgeFSDocumentDisplayStatus | None
    document_id: str
    revision: int
    query_text: str | None
    node_id: str
    filters: TidyFindingFilter
    payload: KnowledgeFSRetrievalTestPayload


class _FacadeAnswers(TypedDict, total=False):
    retrieve_evidence: KnowledgeFSRetrievalTestResponse
    grep_knowledge_fs: KnowledgeFSGrepResponse
    list_knowledge_fs: KnowledgeFSListResponse
    cat_knowledge_fs: KnowledgeFSCatResponse
    list_logical_documents: LogicalDocumentPage
    get_logical_document: LogicalDocument
    get_document_outline: DocumentOutline
    list_document_chunks: DocumentChunkPage
    open_knowledge_fs_node: JsonValue
    get_tidy_settings: TidySettings
    get_tidy_summary: TidySummary
    list_tidy_findings: TidyFindingPage


class FakeKnowledgeFacade(KnowledgeFSDataFacade):
    """The KnowledgeFS data facade as the MCP tools call it.

    Each of those operations is recorded with its keyword arguments, then raises the failure
    prepared for it in ``failures`` or returns the answer prepared in ``answers``. An operation
    with neither was not expected by the test and fails it. Any other facade operation is the real
    one, over a capability issuer that fails the test and a remote that is not configured.
    """

    def __init__(self) -> None:
        """Reject unexpected image checks before any capability or remote access."""

        def reject_images(_profile: object, _ids: object) -> NoReturn:
            raise AssertionError("Unexpected query image admission")

        super().__init__(
            broker=RefusingCapabilityIssuer(),
            remote=UnavailableKnowledgeFSProductRemote(),
            validate_query_images=reject_images,
        )
        self.calls: list[tuple[str, _RecordedArgs]] = []
        self.answers: _FacadeAnswers = {}
        self.failures: dict[str, Exception] = {}

    def _record(self, name: str, **kwargs: Unpack[_RecordedArgs]) -> None:
        """Record supplied arguments, raising the prepared failure or refusing an unprepared operation."""
        self.calls.append((name, kwargs))
        if name in self.failures:
            raise self.failures[name]
        if name not in self.answers:
            raise AssertionError(f"facade.{name} was not expected")

    def called(self) -> list[str]:
        """The operations reached so far, in order."""
        return [name for name, _ in self.calls]

    @override
    def retrieve_evidence(
        self, *, payload: KnowledgeFSRetrievalTestPayload, **actor: Unpack[_ActorArgs]
    ) -> KnowledgeFSRetrievalTestResponse:
        self._record("retrieve_evidence", **actor, payload=payload)
        return self.answers["retrieve_evidence"]

    @override
    def grep_knowledge_fs(self, *, query: KnowledgeFSGrepQuery, **actor: Unpack[_ActorArgs]) -> KnowledgeFSGrepResponse:
        self._record("grep_knowledge_fs", **actor, query=query)
        return self.answers["grep_knowledge_fs"]

    @override
    def list_knowledge_fs(self, *, query: KnowledgeFSListQuery, **actor: Unpack[_ActorArgs]) -> KnowledgeFSListResponse:
        self._record("list_knowledge_fs", **actor, query=query)
        return self.answers["list_knowledge_fs"]

    @override
    def cat_knowledge_fs(self, *, query: KnowledgeFSCatQuery, **actor: Unpack[_ActorArgs]) -> KnowledgeFSCatResponse:
        self._record("cat_knowledge_fs", **actor, query=query)
        return self.answers["cat_knowledge_fs"]

    @override
    def open_knowledge_fs_node(self, *, node_id: str, **actor: Unpack[_ActorArgs]) -> JsonValue:
        self._record("open_knowledge_fs_node", **actor, node_id=node_id)
        return self.answers["open_knowledge_fs_node"]


def _document_detail_gateway(reply: JsonValue) -> RemoteDocumentDetailGateway:
    return RemoteDocumentDetailGateway(remote=KnowledgeFSRemoteCalls(load_remote=lambda: RecordingRemote(reply=reply)))


def document_outline(reply: JsonValue) -> DocumentOutline:
    """The outline record the Document detail gateway reads from a KnowledgeFS reply."""
    grant = space_grant(KnowledgeFSOperation.GET_DOCUMENT_OUTLINE)
    return _document_detail_gateway(reply).get_outline(grant=grant, document_id="document")


def document_chunk_page(reply: JsonValue) -> DocumentChunkPage:
    """The chunk page record the Document detail gateway reads from a KnowledgeFS reply."""
    grant = space_grant(KnowledgeFSOperation.LIST_DOCUMENT_CHUNKS)
    return _document_detail_gateway(reply).list_chunks(
        grant=grant, document_id="document", revision=1, cursor=None, query_text=None
    )


class FakeKnowledgeDocumentDetail(DocumentDetailService):
    """Document detail as the MCP tools call it, recorded and answered through the fake facade's call log."""

    def __init__(self, facade: FakeKnowledgeFacade) -> None:
        self._facade = facade

    @override
    def get_outline(self, *, context: RequestContext, control_space_id: str, document_id: str) -> DocumentOutline:
        self._facade._record(
            "get_document_outline",
            tenant_id=context.active_workspace_id,
            account_id=context.account_id,
            control_space_id=control_space_id,
            document_id=document_id,
        )
        return self._facade.answers["get_document_outline"]

    @override
    def list_chunks(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        document_id: str,
        revision: int,
        cursor: str | None,
        query_text: str | None,
    ) -> DocumentChunkPage:
        # The MCP tools never search inside a document, so the call log keeps only what they vary.
        if query_text is not None:
            raise AssertionError("MCP tools do not search the chunks of a document")
        self._facade._record(
            "list_document_chunks",
            tenant_id=context.active_workspace_id,
            account_id=context.account_id,
            control_space_id=control_space_id,
            document_id=document_id,
            revision=revision,
            cursor=cursor,
        )
        return self._facade.answers["list_document_chunks"]


class FakeKnowledgeDocuments(DocumentsService):
    """Documents as the MCP tools call it, recorded and answered through the fake facade's call log."""

    def __init__(self, facade: FakeKnowledgeFacade) -> None:
        self._facade = facade

    @override
    def list_logical_documents(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        cursor: str | None,
        limit: int,
        query: str | None,
        status: KnowledgeFSDocumentDisplayStatus | None,
    ) -> LogicalDocumentPage:
        # The MCP tools never filter the document list, so the call log keeps only what they vary.
        if query is not None or status is not None:
            raise AssertionError("MCP tools do not filter the document list")
        self._facade._record(
            "list_logical_documents",
            tenant_id=context.active_workspace_id,
            account_id=context.account_id,
            control_space_id=control_space_id,
            cursor=cursor,
            limit=limit,
        )
        return self._facade.answers["list_logical_documents"]

    @override
    def get_logical_document(
        self, *, context: RequestContext, control_space_id: str, document_id: str
    ) -> LogicalDocument:
        self._facade._record(
            "get_logical_document",
            tenant_id=context.active_workspace_id,
            account_id=context.account_id,
            control_space_id=control_space_id,
            document_id=document_id,
        )
        return self._facade.answers["get_logical_document"]


class FakeKnowledgeTidy(TidyService):
    """Tidy as the MCP tools call it, recorded and answered through the fake facade's call log."""

    def __init__(self, facade: FakeKnowledgeFacade) -> None:
        self._facade = facade

    @override
    def get_summary(self, *, context: RequestContext, control_space_id: str) -> TidySummary:
        self._facade._record(
            "get_tidy_summary",
            tenant_id=context.active_workspace_id,
            account_id=context.account_id,
            control_space_id=control_space_id,
        )
        return self._facade.answers["get_tidy_summary"]

    @override
    def get_settings(self, *, context: RequestContext, control_space_id: str) -> TidySettings:
        self._facade._record(
            "get_tidy_settings",
            tenant_id=context.active_workspace_id,
            account_id=context.account_id,
            control_space_id=control_space_id,
        )
        return self._facade.answers["get_tidy_settings"]

    @override
    def list_findings(
        self, *, context: RequestContext, control_space_id: str, filters: TidyFindingFilter
    ) -> TidyFindingPage:
        self._facade._record(
            "list_tidy_findings",
            tenant_id=context.active_workspace_id,
            account_id=context.account_id,
            control_space_id=control_space_id,
            filters=filters,
        )
        return self._facade.answers["list_tidy_findings"]


@dataclass(frozen=True)
class FakeKnowledgeRuntime:
    """The two parts of the KnowledgeFS runtime the agent and Tidy routes read."""

    facade: object
    product: object = None


# Where the knowledge MCP server resolves the KnowledgeFS runtime.
KNOWLEDGE_FS_RUNTIME: Final = "extensions.application_services.knowledge_agent.get_knowledge_fs_runtime"
# What the composition root reads Agent Knowledge Base availability from.
KNOWLEDGE_FS_FEATURES: Final = "extensions.application_services.knowledge_agent.get_knowledge_fs_features"


@dataclass(frozen=True)
class KnowledgeAgentApplicationServices:
    """The application-service groups the MCP, sign-in, discovery and console connection routes read."""

    authorization_server: AuthorizationServerServices
    knowledge_agent: KnowledgeAgentServices


@dataclass(frozen=True)
class AuthorizationServerApplicationServices:
    """The application-service group the discovery and account routes read."""

    authorization_server: AuthorizationServerServices


def deployment_application_services(sessions: sessionmaker[Session]) -> AuthorizationServerApplicationServices:
    """The authorization server exactly as the composition root builds it from the current configuration."""
    return AuthorizationServerApplicationServices(
        authorization_server=build_authorization_server_services(
            database_client=sessions,
            redis=redis_client,
            knowledge_policy=build_knowledge_agent_policy(database_client=sessions),
            workspaces=WorkspaceRepository(session_factory=sessions),
        )
    )


def world_application_services(
    world: World, facade: FakeKnowledgeFacade, *, urls: AuthorizationUrlSettings = CONFIGURED_URLS
) -> KnowledgeAgentApplicationServices:
    """The composition root's groups over the world's services; the MCP tools answer from ``facade``.

    The MCP server resolves its runtime through ``KNOWLEDGE_FS_RUNTIME``, which a test points at a
    ``FakeKnowledgeRuntime``.
    """
    openapi = world.registry.by_path(OPENAPI_RESOURCE.path)
    authorization_server = AuthorizationServerServices(
        server=world.authorization,
        verifier=world.verifier,
        connections=world.connections,
        knowledge_tokens=PersonalTokenIssuer(
            resource=world.registry.served(KNOWLEDGE_RESOURCE.path), grants=world.grant_store
        ),
        urls=urls,
        # A world that does not register the openapi server does not offer it.
        openapi=openapi
        or ProtectedResource(spec=OPENAPI_RESOURCE, policy=OpenApiResourcePolicy(enabled=lambda: False)),
    )
    return KnowledgeAgentApplicationServices(
        authorization_server=authorization_server,
        knowledge_agent=build_knowledge_agent_services(
            database_client=world.sessions,
            policy=world.policy,
            accounts=SQLAlchemyAccountRepository(session_factory=world.sessions),
            roles=WorkspaceRepository(session_factory=world.sessions),
            authorization_server=authorization_server,
            document_detail=FakeKnowledgeDocumentDetail(facade),
            documents=FakeKnowledgeDocuments(facade),
            tidy=FakeKnowledgeTidy(facade),
        ),
    )


def knowledge_fs_features(*, enabled: bool) -> KnowledgeFSFeatures:
    """The deployment's Agent Knowledge Base availability, on or off."""
    return KnowledgeFSFeatures(enabled=enabled, upload_enabled=enabled, agent_enabled=False)


@dataclass(frozen=True)
class SpaceSummary:
    name: str
    description: str | None = None


@dataclass(frozen=True)
class SpaceRow:
    """One knowledge base of the workspace listing; ``technical_summary`` is absent while it is being built."""

    control_space_id: str
    technical_summary: SpaceSummary | None = None


@dataclass(frozen=True)
class SpaceListing:
    data: list[SpaceRow] = field(default_factory=list)


def json_rows(value: object) -> list[dict[str, Any]]:
    """``value`` as the JSON array of objects a test expects it to be; anything else fails the test."""
    assert isinstance(value, list), value
    assert all(isinstance(row, dict) for row in value), value
    return value


def set_role(world: World, account_id: str, role: TenantAccountRole | None) -> None:
    """Make ``role`` the account's role in the world's workspace; None removes it from the workspace."""
    with world.sessions.begin() as session:
        session.execute(
            sa.delete(TenantAccountJoin).where(
                TenantAccountJoin.tenant_id == world.tenant, TenantAccountJoin.account_id == account_id
            )
        )
        if role is not None:
            session.add(TenantAccountJoin(tenant_id=world.tenant, account_id=account_id, role=role))


@dataclass
class World:
    """One workspace with a normal member and an owner, and the real service over fakes."""

    tenant: str
    member: str
    admin: str
    member_account: Account
    admin_account: Account
    authentication: KnowledgeAgentBearerAuthentication
    policy: KnowledgeAgentAccessPolicy
    agent_connections: KnowledgeAgentConnectionService
    connections: Connections
    grant_store: SQLAlchemyGrantRepository
    knowledge_connections: SQLAlchemyKnowledgeAgentConnectionRepository
    verifier: BearerVerifier
    authorization: AuthorizationServer
    registry: ResourceRegistry
    sessions: sessionmaker[Session]
    redis: FakeRedis
    spaces: FakeSpaces
    documents: dict[str, dict[str, object]]
    # Metadata URLs whose document is too large to read.
    oversized: set[str]
    deployment: DeploymentSwitch


def openapi_server(*, switch: DeploymentSwitch) -> ProtectedResource:
    """The openapi MCP server, on while ``switch`` is, for a world's ``other_resources``."""
    return ProtectedResource(spec=OPENAPI_RESOURCE, policy=OpenApiResourcePolicy(enabled=lambda: switch.on))


def _no_metadata_documents(_url: str) -> tuple[int, bytes | None]:
    return 404, b""


def client_registry(
    session_factory: sessionmaker[Session],
    *,
    fetch_client_metadata: ClientMetadataFetcher = _no_metadata_documents,
    redis: FakeRedis | None = None,
    clock: Clock = utc_now,
    settings: AuthorizationServerSettings = SETTINGS,
) -> ClientRegistry:
    """The client registry over the test database, with registration counted in ``redis``."""
    return ClientRegistry(
        settings=settings,
        clients=SQLAlchemyOAuthClientRepository(session_factory=session_factory),
        rate_limit=RedisRegistrationRateLimit(redis or FakeRedis()),
        fetch_client_metadata=fetch_client_metadata,
        clock=clock,
    )


@contextmanager
def knowledge_agent_world(
    session_factory: sessionmaker[Session],
    redis: FakeRedis | None = None,
    *,
    clock: Callable[[], datetime] = utc_now,
    settings: AuthorizationServerSettings = SETTINGS,
    other_resources: Iterable[ProtectedResource] = (),
) -> Generator[World]:
    """Seed the workspace and build the service.

    ``redis`` lets a test supply an instrumented fake, ``clock`` a time it controls, ``settings``
    what the deployment configured and ``other_resources`` what is registered besides the knowledge endpoint.
    """
    with session_factory.begin() as session:
        tenant = Tenant(name="Acme")
        member = Account(name="Mia", email="mia@example.com", status=AccountStatus.ACTIVE)
        admin = Account(name="Olivia", email="olivia@example.com", status=AccountStatus.ACTIVE)
        session.add_all([tenant, member, admin])
        session.flush()
        session.add_all(
            [
                TenantAccountJoin(tenant_id=tenant.id, account_id=member.id, role=TenantAccountRole.NORMAL),
                TenantAccountJoin(tenant_id=tenant.id, account_id=admin.id, role=TenantAccountRole.OWNER),
            ]
        )
        session.flush()
        session.expunge_all()
    redis = redis or FakeRedis()
    spaces = FakeSpaces(readable={"kb-handbook", "kb-finance", "kb-board"}, blocked={"kb-board"})
    documents: dict[str, dict[str, object]] = {}
    oversized: set[str] = set()
    deployment = DeploymentSwitch()

    def fetch_client_metadata(url: str) -> tuple[int, bytes | None]:
        if url in oversized:
            return 200, None
        return (200, json.dumps(documents[url]).encode()) if url in documents else (404, b"")

    knowledge_connections = SQLAlchemyKnowledgeAgentConnectionRepository(session_factory=session_factory)
    policy = KnowledgeAgentAccessPolicy(spaces=spaces, switch=knowledge_connections, enabled=lambda: deployment.on)
    grant_store = SQLAlchemyGrantRepository(session_factory=session_factory, redis_client=redis, clock=clock)
    clients = client_registry(
        session_factory, fetch_client_metadata=fetch_client_metadata, redis=redis, clock=clock, settings=settings
    )
    knowledge = ProtectedResource(
        spec=KNOWLEDGE_RESOURCE,
        policy=KnowledgeAgentResourcePolicy(policy=policy, connections=knowledge_connections),
    )
    registry = ResourceRegistry([knowledge, *other_resources], default=knowledge, root_path=KNOWLEDGE_ORIGINAL_PATH)
    verifier = TokenVerifier(
        lookup=SQLAlchemyOAuthAccessTokenRepository(session_factory=session_factory, redis_client=redis),
        resources=registry,
        ungranted_path=OPENAPI_RESOURCE.path,
    )
    connections = Connections(resources=registry, grants=grant_store, clock=clock)
    agent_connections = KnowledgeAgentConnectionService(
        issuer=PersonalTokenIssuer(resource=knowledge, grants=grant_store),
        directory=connections,
        connections=knowledge_connections,
        switch=knowledge_connections,
        accounts=SQLAlchemyAccountRepository(session_factory=session_factory),
        roles=WorkspaceRepository(session_factory=session_factory),
        policy=policy,
        clock=clock,
    )
    authorization = AuthorizationServer(
        settings=settings,
        resources=registry,
        grants=grant_store,
        codes=RedisAuthorizationCodeStore(redis),
        clients=clients,
        workspaces=WorkspaceRepository(session_factory=session_factory),
        clock=clock,
    )
    yield World(
        tenant=tenant.id,
        member=member.id,
        admin=admin.id,
        member_account=member,
        admin_account=admin,
        authentication=KnowledgeAgentBearerAuthentication(
            verifier=verifier, connections=knowledge_connections, clock=clock
        ),
        policy=policy,
        agent_connections=agent_connections,
        connections=connections,
        grant_store=grant_store,
        knowledge_connections=knowledge_connections,
        verifier=verifier,
        authorization=authorization,
        registry=registry,
        sessions=session_factory,
        redis=redis,
        spaces=spaces,
        documents=documents,
        oversized=oversized,
        deployment=deployment,
    )


def bearer_refusal(world: World, token: str) -> type[KnowledgeAgentError] | None:
    """The refusal the knowledge endpoint's authentication raises for ``token``; None when it is admitted."""
    try:
        world.authentication.authenticate(token)
    except KnowledgeAgentError as refused:
        return type(refused)
    return None


def console(world: World, account_id: str | None = None, *, tenant_id: str | None = None) -> RequestContext:
    """A Console request of ``account_id`` (default: the member) in ``tenant_id`` (default: the world's workspace)."""
    return RequestContext(
        request_id="console-request",
        trace_id=None,
        account_id=account_id or world.member,
        active_workspace_id=tenant_id or world.tenant,
    )


def token_request(
    *knowledge_base_ids: str, name: str = "CI", expires_in_days: int | None = PERSONAL_TOKEN_DEFAULT_DAYS
) -> PersonalTokenRequest:
    """A personal token request as the Console sends it; the expiry defaults as the Console payload does."""
    return PersonalTokenRequest(name=name, knowledge_base_ids=knowledge_base_ids, expires_in_days=expires_in_days)


def pkce() -> tuple[str, str]:
    """A fresh PKCE verifier and its S256 challenge."""
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


_NO_PARAMETERS = AuthorizationRequest(
    response_type=None,
    client_id=None,
    redirect_uri=None,
    code_challenge=None,
    code_challenge_method=None,
    state=None,
    scope=None,
    resource=None,
)


def authorization_request(**params: str | None) -> AuthorizationRequest:
    """An authorization request carrying ``params``; every other parameter is absent."""
    return dataclasses.replace(_NO_PARAMETERS, **params)


def consent_answer(
    world: World,
    *,
    approve: bool = True,
    reach: Reach | None = None,
    scopes: Iterable[str] | None = None,
    knowledge_bases: object | None = None,
) -> ConsentAnswer:
    """The member's answer as the consent page sends it for the world's workspace; ``None`` leaves that answer out."""
    return ConsentAnswer(
        approve=approve,
        workspace_id=world.tenant,
        reach=reach,
        scopes=None if scopes is None else tuple(scopes),
        resource_field=knowledge_bases,
    )


def decide(
    world: World,
    *,
    client_id: str,
    resource: str | None,
    redirect_uri: str = CALLBACK,
    scope: str | None = None,
    answer: ConsentAnswer | None = None,
) -> dict[str, str]:
    """The member approves a client's authorization request with ``answer``, by default an empty approval.

    Returns the code, its verifier and resource. ``resource`` or ``scope`` None leaves that
    parameter out of the request.
    """
    verifier, challenge = pkce()
    request = authorization_request(
        response_type="code",
        client_id=client_id,
        redirect_uri=redirect_uri,
        code_challenge=challenge,
        code_challenge_method="S256",
        state="s-1",
        resource=resource,
        scope=scope,
    )
    decided = world.authorization.decide(console(world), request, answer or consent_answer(world), urls=URLS)
    query = parse_qs(urlsplit(decided).query)
    assert query["state"] == ["s-1"]
    assert query["iss"] == [URLS.issuer]
    flow = {"code": query["code"][0], "verifier": verifier, "client_id": client_id}
    if resource is not None:
        flow["resource"] = resource
    return flow


def authorize(
    world: World,
    *,
    client_id: str,
    spaces: list[str] | None = None,
    redirect_uri: str = CALLBACK,
    resource: str | None = MCP_URL,
    scope: str | None = None,
    reach: Reach | None = None,
    scopes: list[str] | None = None,
) -> dict[str, str]:
    """The member approves a client's authorization request; returns the code, its verifier and resource.

    ``spaces`` are the knowledge bases chosen on the consent page; ``reach`` and ``scopes`` the
    member's other answers. Each left None is left out of the answer.
    """
    knowledge_bases = None if spaces is None else {"knowledge_base_ids": spaces}
    answer = consent_answer(world, reach=reach, scopes=scopes, knowledge_bases=knowledge_bases)
    return decide(world, client_id=client_id, resource=resource, redirect_uri=redirect_uri, scope=scope, answer=answer)


def sign_in_request(client_id: str | None, **overrides: str | None) -> AuthorizationRequest:
    """A valid authorization request of ``client_id`` for the default server, with ``overrides`` replaced."""
    _, challenge = pkce()
    return authorization_request(
        **{
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": CALLBACK,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            **overrides,
        }
    )


def register(world: World, name: str = "Claude Code") -> str:
    """Dynamically register a loopback client and return its client id."""
    return world.authorization.register_client(
        {"client_name": name, "redirect_uris": ["http://127.0.0.1/callback"]}, ip_address="10.0.0.1"
    ).client_id


def code_form(flow: dict[str, str]) -> dict[str, str]:
    """The token-endpoint form that redeems an authorization code, at the resource the flow signed in to."""
    form = {
        "grant_type": "authorization_code",
        "code": flow["code"],
        "client_id": flow["client_id"],
        "code_verifier": flow["verifier"],
    }
    if "resource" in flow:
        form["resource"] = flow["resource"]
    return form


def exchange(world: World, flow: dict[str, str]) -> OAuthTokens:
    """Redeem an authorization code at the token endpoint."""
    return world.authorization.exchange_token(code_form(flow), URLS)


def token_error(world: World, form: Mapping[str, object]) -> OAuthError:
    """The token endpoint's refusal of ``form``; fails the test when it is accepted."""
    try:
        world.authorization.exchange_token(dict(form), URLS)
    except OAuthError as refused:
        return refused
    raise AssertionError("the token endpoint accepted the form")


def live_grants(world: World) -> list[str]:
    """The ids of the grants not revoked."""
    with world.sessions() as session:
        return list(session.scalars(sa.select(OAuthGrant.id).where(OAuthGrant.revoked_at.is_(None))))


def revoke_form(token: str) -> dict[str, str]:
    """The RFC 7009 revocation form for ``token``."""
    return {"token": token}


def bearer(token: str) -> dict[str, str]:
    """The ``Authorization`` header that presents ``token``."""
    return {"Authorization": f"Bearer {token}"}


INITIALIZE: dict[str, JsonValue] = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}},
}


def _device_token(world: World, token_type: TokenType, *, account_id: str | None, subject_issuer: str) -> str:
    """A device-flow bearer: a token row with no grant, written by the device token repository."""
    token = f"{token_type.prefix}{secrets.token_urlsafe(32)}"
    redis = RedisClientWrapper()
    redis.initialize(world.redis)  # type: ignore[arg-type]
    SQLAlchemyOAuthDeviceTokenRepository(session_factory=world.sessions, redis=redis).rotate_token(
        OAuthDeviceTokenWrite(
            subject_email=f"{token_type.value}@example.com",
            subject_issuer=subject_issuer,
            account_id=account_id,
            client_id="difyctl",
            device_label="laptop",
            prefix=token_type.prefix,
            token_hash=sha256_hex(token),
            expires_at=utc_now() + timedelta(days=1),
        )
    )
    return token


def _relabel(world: World, token: str, prefix: str) -> str:
    """``token`` and its row re-labelled with ``prefix``, as a token issued under that prefix would be."""
    relabelled = prefix + token.removeprefix(TokenType.OAUTH_ACCOUNT.prefix)
    with world.sessions.begin() as session:
        session.execute(
            sa.update(OAuthAccessToken)
            .where(OAuthAccessToken.token_hash == sha256_hex(token))
            .values(prefix=prefix, token_hash=sha256_hex(relabelled))
        )
    return relabelled


def issue_tokens(world: World) -> dict[str, str]:
    """One bearer of each kind, by name, issued through the real flows; the world must register the openapi server.

    Sign-in issues the grant-bound ``dfoa_`` rows and the refresh token; ``knowledge_dfok`` is a
    second knowledge sign-in re-labelled with the legacy prefix. Device rows have no grant.
    ``personal_dpat`` has no row.
    """
    knowledge = exchange(world, authorize(world, client_id=register(world), spaces=["kb-handbook"]))
    legacy = exchange(world, authorize(world, client_id=register(world, "Codex"), spaces=["kb-handbook"]))
    openapi = exchange(world, authorize(world, client_id=register(world, "Cursor"), resource=OPENAPI_URL))
    return {
        "knowledge_dfoa": knowledge.access_token,
        "knowledge_dfok": _relabel(world, legacy.access_token, "dfok_"),
        "openapi_dfoa": openapi.access_token,
        "refresh_dfor": openapi.refresh_token,
        "device_dfoa": _device_token(
            world, TokenType.OAUTH_ACCOUNT, account_id=world.member, subject_issuer=ACCOUNT_ISSUER_SENTINEL
        ),
        "device_dfoe": _device_token(
            world, TokenType.OAUTH_EXTERNAL_SSO, account_id=None, subject_issuer="https://idp.example.test"
        ),
        "personal_dpat": TokenType.PERSONAL_ACCESS.prefix + "a" * 43,
    }
