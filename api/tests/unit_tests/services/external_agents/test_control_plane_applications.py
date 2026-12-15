"""Control-plane behavior over actual scoped SQL repositories and typed IO ports.

These tests cross application/repository boundaries: proof consumption, immutable
connection revisions, display generations, file intents and Invocation commands
are persisted. The only deterministic ports replace external secret/network/blob
IO; they never fabricate ORM construction or bypass an application constructor.
"""

import copy
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import override

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from adapters.external_agents.control_adapters import DifyExternalIconURLs
from extensions.storage.storage_type import StorageType
from machinery.context import RequestContext
from models.account import TenantAccountJoin, TenantAccountRole
from models.agent import WorkflowAgentNodeBinding
from models.base import TypeBase
from models.enums import CreatorUserRole
from models.external_agent import (
    ExternalAgentFileLease,
    ExternalAgentHead,
    ExternalAgentInvocation,
    ExternalAgentOperation,
    ExternalAgentVerification,
)
from models.external_agent_trace import ExternalAgentDataTombstone, ExternalAgentTraceUsageSummary
from models.model import Tag, TagBinding, UploadFile
from models.workflow import Workflow
from repositories.external_agents.asset_repository import ExternalAssetRepository
from repositories.external_agents.observability_repository import ExternalObservabilityRepository
from repositories.external_agents.test_file_repository import ExternalTestFileRepository
from services.external_agents.asset_service import ExternalAssetService
from services.external_agents.contracts import (
    ExternalAgentConflictError,
    ExternalAgentForbiddenError,
    ExternalAgentIdempotencyConflictError,
    ExternalAgentInvalidInputError,
    ExternalAgentLimits,
    ExternalAgentNotFoundError,
    ExternalAgentVerificationFailedError,
    ExternalAsset,
    OperationResult,
    VerificationEvidence,
)
from services.external_agents.file_profile import FileLimits
from services.external_agents.invocation_service import ExternalInvocationService
from services.external_agents.io_contracts import (
    ExternalIOError,
    FileBlob,
    FileWriteReservation,
    JsonObject,
    OutputField,
    OutputFieldKind,
)
from services.external_agents.protocol import (
    TRACEABILITY_URI,
    ConnectionSpec,
    GatewayError,
    VerificationAuthCheck,
    VerificationResult,
)
from services.external_agents.runtime_contracts import (
    OVERVIEW_TEST_FILE_RESULTS,
    CancelState,
    Invocation,
    LocalState,
    RuntimeConflictError,
    TimeoutPolicy,
    WaitPolicy,
)
from services.external_agents.test_service import ExternalTestService
from services.external_agents.traceability import TraceLimits
from services.rbac.builtin import builtin_permissions
from tests.unit_tests.repositories.external_agents.test_runtime_repository import (
    Clock,
    Domain,
    RemoteAgent,
    bound_engine,
    command,
    domain,
    stored,
    uid,
)
from tests.unit_tests.repositories.external_agents.test_runtime_repository import (
    service as runtime_service,
)

__all__ = ["domain"]


class MembershipAccess:
    """Resolve actual SQL membership; explicit visibility is a trusted policy result."""

    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self.sessions = sessions
        self.visibility: frozenset[str] | None = None
        self.reference_ids: frozenset[str] = frozenset()

    def role(self, context: RequestContext) -> str | None:
        with self.sessions() as session:
            role = session.scalar(
                select(TenantAccountJoin.role).where(
                    TenantAccountJoin.tenant_id == context.active_workspace_id,
                    TenantAccountJoin.account_id == context.account_id,
                )
            )
            return str(role) if role is not None else None

    def visible_agent_ids(self, context: RequestContext) -> frozenset[str] | None:
        assert context.account_id
        return self.visibility

    def permission_keys(
        self, context: RequestContext, assets: Sequence[ExternalAsset]
    ) -> Mapping[str, tuple[str, ...]]:
        """Use actual legacy membership; production RBAC projection has separate adapter tests."""
        role = self.role(context)
        assert role is not None
        keys = tuple(builtin_permissions(TenantAccountRole(role)).agent.default_permission_keys)
        return {asset.id: keys for asset in assets}

    def reference_app_ids(self, context: RequestContext, agent_id: str) -> frozenset[str]:
        assert self.role(context) in {"owner", "admin", "editor"}
        assert agent_id
        return self.reference_ids

    def reference_list_app_ids(self, context: RequestContext) -> frozenset[str] | None:
        """Reuse this fixture's explicit App policy after reading real membership."""
        role = self.role(context)
        if role == "normal":
            return None
        if role not in {"owner", "admin", "editor"}:
            raise ExternalAgentForbiddenError("Workspace membership is required.")
        return self.reference_ids


class TenantSecrets:
    """Opaque tenant-owned values; changing the plaintext produces a new revision."""

    def __init__(self) -> None:
        self.values: dict[str, tuple[str, str]] = {}

    def encrypt(self, tenant_id: str, plaintext: str) -> str:
        sealed = "sealed-" + uid()
        self.values[sealed] = (tenant_id, plaintext)
        return sealed

    def decrypt(self, tenant_id: str, ciphertext: str) -> str:
        owner, value = self.values[ciphertext]
        assert owner == tenant_id
        return value

    def matches(self, tenant_id: str, ciphertext: str, plaintext: str) -> bool:
        return self.decrypt(tenant_id, ciphertext) == plaintext


class ReadOnlyProfileGateway(RemoteAgent):
    """A stateful protocol port keeps Verify distinct from business dispatch."""

    def __init__(self) -> None:
        super().__init__()
        self.verified: list[ConnectionSpec] = []
        self.failure: GatewayError | None = None
        self.auth_scope: VerificationAuthCheck = VerificationAuthCheck.NOT_EXERCISED
        self.card: JsonObject = {
            "name": "Remote declaration",
            "description": "Remote description",
            "version": "1.0",
            "defaultInputModes": ["text/plain"],
            "defaultOutputModes": ["text/plain"],
            "capabilities": {"streaming": False, "extensions": [{"uri": TRACEABILITY_URI}]},
            "skills": [],
            "securitySchemes": {"bearer": {"httpAuthSecurityScheme": {"scheme": "bearer"}}},
        }

    @override
    def verify(self, connection: ConnectionSpec, *, timeout_seconds: float = 30) -> VerificationResult:
        assert timeout_seconds == 30
        self.verified.append(connection)
        if self.failure is not None:
            raise self.failure
        return VerificationResult(
            card=copy.deepcopy(self.card),
            interface_url=connection.endpoint + "/a2a",
            remote_tenant=None,
            auth_check=self.auth_scope,
            card_fingerprint=sha256(json.dumps(self.card, sort_keys=True).encode()).hexdigest(),
            streaming=False,
            required_extensions=(),
        )


class OwnedUploads:
    """Deterministic owned blob IO with real persisted upload/expiry transitions."""

    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self.sessions = sessions
        self.blobs: dict[str, bytes] = {}
        self.owners: dict[str, tuple[str, str]] = {}
        self.plans: list[FileWriteReservation] = []
        self.fail_upload = False
        self.fail_remove = False
        self.expire_on_upload = False
        self.fetches: list[str] = []
        self.fetch_failure = False

    def plan(self, context: RequestContext, blob: FileBlob) -> FileWriteReservation:
        assert blob.data
        plan = FileWriteReservation(file_id=uid(), storage_key="test/" + uid())
        self.owners[plan.file_id] = (context.active_workspace_id, context.account_id)
        self.plans.append(plan)
        return plan

    def upload(self, context: RequestContext, blob: FileBlob, *, reserved_file_id: str) -> str:
        assert self.owners[reserved_file_id] == (context.active_workspace_id, context.account_id)
        self.blobs[reserved_file_id] = blob.data
        plan = next(item for item in self.plans if item.file_id == reserved_file_id)
        with self.sessions.begin() as session:
            uploaded = UploadFile(
                tenant_id=context.active_workspace_id,
                storage_type=StorageType.LOCAL,
                key=plan.storage_key,
                name=blob.filename,
                size=len(blob.data),
                extension=blob.filename.rsplit(".", 1)[-1],
                mime_type=blob.media_type,
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by=context.account_id,
                created_at=datetime.now(UTC).replace(tzinfo=None),
                used=False,
            )
            uploaded.id = reserved_file_id
            session.add(uploaded)
        if self.expire_on_upload:
            with self.sessions.begin() as session:
                lease = session.scalars(
                    select(ExternalAgentFileLease).where(
                        ExternalAgentFileLease.file_id == reserved_file_id,
                        ExternalAgentFileLease.tenant_id == context.active_workspace_id,
                        ExternalAgentFileLease.owner_id == context.account_id,
                    )
                ).one()
                lease.expires_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=1)
        if self.fail_upload:
            raise OSError("Simulated object-store acknowledgement loss.")
        return reserved_file_id

    def remove(self, context: RequestContext, plan: FileWriteReservation) -> None:
        assert self.owners[plan.file_id] == (context.active_workspace_id, context.account_id)
        if self.fail_remove:
            raise OSError("Simulated cleanup outage.")
        self.blobs.pop(plan.file_id, None)
        with self.sessions.begin() as session:
            uploaded = session.get(UploadFile, plan.file_id)
            if uploaded is not None:
                session.delete(uploaded)

    def fetch(self, context: RequestContext, *, url: str, filename: str | None, media_type: str | None) -> FileBlob:
        assert context.account_id
        assert url == "https://files.example.test/allowed.txt"
        self.fetches.append(url)
        if self.fetch_failure:
            raise ExternalIOError("file_fetch_failed", "Controlled URL fetch failure.")
        return FileBlob(filename=filename or "download.txt", media_type=media_type or "text/plain", data=b"bytes")


@dataclass
class ControlPlane:
    database: Domain
    context: RequestContext
    assets: ExternalAssetService
    tests: ExternalTestService
    store: ExternalAssetRepository
    access: MembershipAccess
    gateway: ReadOnlyProfileGateway
    secrets: TenantSecrets
    uploads: OwnedUploads
    runtime: ExternalInvocationService
    clock: Clock

    def role(self, role: TenantAccountRole | None) -> None:
        with self.database[1].begin() as session:
            row = session.scalars(
                select(TenantAccountJoin).where(
                    TenantAccountJoin.tenant_id == self.context.active_workspace_id,
                    TenantAccountJoin.account_id == self.context.account_id,
                )
            ).one()
            if role is None:
                session.delete(row)
            else:
                row.role = role

    def verify(
        self, *, agent: str | None = None, auth: str = "none", action: str = "remove", credential: str | None = None
    ) -> VerificationEvidence:
        revision = (
            self.store.get_asset(
                tenant_id=self.context.active_workspace_id, agent_id=agent
            ).active_connection_revision_id
            if agent
            else None
        )
        return self.assets.verify(
            self.context,
            endpoint="https://control.example.test",
            auth_type=auth,
            credential_action=action,
            credential=credential,
            agent_id=agent,
            expected_connection_revision_id=revision,
        )

    def create(
        self, *, metadata: dict[str, object] | None = None, proof: VerificationEvidence | None = None
    ) -> OperationResult:
        evidence = proof or self.verify()
        return self.assets.create(
            self.context,
            verification_id=evidence.id,
            metadata=metadata or {"name": "Local " + uid()},
            operation_key=uid(),
        )

    def start(
        self,
        *,
        agent: str | None = None,
        page: str = "page",
        key: str = "run",
        generation: int = 1,
        text: str = "Task",
        leases: tuple[str, ...] = (),
        outputs: tuple[OutputField, ...] | None = (OutputField(name="text", kind=OutputFieldKind.STRING),),
    ) -> Invocation:
        return self.tests.start(
            self.context,
            agent_id=agent or self.database[3],
            page_session_id=page,
            expected_generation=generation,
            idempotency_key=key,
            task_text=text,
            input_lease_ids=leases,
            outputs=outputs,
            policy=WaitPolicy(),
        )


@pytest.fixture
def control(domain: Domain) -> ControlPlane:
    repo, sessions, scope, _, _ = domain
    engine = bound_engine(sessions)
    TypeBase.metadata.create_all(
        engine,
        tables=[
            TypeBase.metadata.tables[model.__tablename__]
            for model in (
                ExternalAgentVerification,
                UploadFile,
                ExternalAgentOperation,
                Workflow,
                WorkflowAgentNodeBinding,
                ExternalAgentTraceUsageSummary,
                Tag,
                TagBinding,
            )
        ],
    )
    context = RequestContext("control", None, scope.initiator_id, scope.tenant_id)
    gateway, access, secrets, uploads = (
        ReadOnlyProfileGateway(),
        MembershipAccess(sessions),
        TenantSecrets(),
        OwnedUploads(sessions),
    )
    runtime, clock, _, _ = runtime_service(domain, gateway)
    clock.value = datetime.now(UTC)
    assets = ExternalAssetService(
        store=ExternalAssetRepository(session_factory=sessions),
        access=access,
        permissions=access,
        reference_access=access,
        icons=DifyExternalIconURLs(),
        gateway=gateway,
        secrets=secrets,
        clock=clock.now,
        new_id=uid,
        limits=ExternalAgentLimits(),
    )
    limits = FileLimits()
    tests = ExternalTestService(
        assets=ExternalAssetRepository(session_factory=sessions),
        access=access,
        runtime=runtime,
        files=ExternalTestFileRepository(sessions=sessions, limits=limits),
        uploads=uploads,
        limits=limits,
        max_variable_bytes=16,
        statistics=ExternalObservabilityRepository(sessions=sessions, limits=TraceLimits()),
        clock=clock,
    )
    return ControlPlane(
        domain,
        context,
        assets,
        tests,
        ExternalAssetRepository(session_factory=sessions),
        access,
        gateway,
        secrets,
        uploads,
        runtime,
        clock,
    )


def test_verify_consumption_recovery_and_public_detail_never_return_credentials(control: ControlPlane) -> None:
    proof = control.verify(auth="bearer", action="replace", credential="synthetic-token")
    assert proof.auth_check == "not_exercised"
    assert proof.credential_ciphertext
    assert control.gateway.sent == []
    first = control.assets.create(
        control.context, verification_id=proof.id, metadata={"name": "Local alias"}, operation_key="save"
    )
    recovered = control.assets.operation(control.context, first.id)
    assert recovered == first
    assert (
        control.assets.create(
            control.context, verification_id=proof.id, metadata={"name": "Local alias"}, operation_key="save"
        )
        == first
    )
    with pytest.raises(ExternalAgentIdempotencyConflictError):
        control.assets.create(
            control.context, verification_id=proof.id, metadata={"name": "Changed"}, operation_key="save"
        )
    detail = control.assets.detail(control.context, first.resource_id)
    assert detail["asset"]["name"] == "Local alias"
    assert detail["connection"]["has_credential"] is True
    assert "securitySchemes" not in detail["connection"]["card"]
    assert "credential_ciphertext" not in detail["connection"]
    assert "synthetic-token" not in json.dumps(detail, default=str)
    with control.database[1]() as session:
        saved = stored(session, ExternalAgentVerification, proof.id)
        assert saved.consumed_at is not None
        assert saved.credential_ciphertext is None
    assert control.gateway.sent == []


def test_bearer_keep_same_replace_new_replace_and_remove_obey_revision_cas(control: ControlPlane) -> None:
    created = control.create(proof=control.verify(auth="bearer", action="replace", credential="first-token"))
    agent = created.resource_id
    initial = control.store.get_asset(tenant_id=control.context.active_workspace_id, agent_id=agent)
    for action, credential in (("keep", None), ("replace", "first-token")):
        proof = control.verify(agent=agent, auth="bearer", action=action, credential=credential)
        before = control.store.get_asset(tenant_id=control.context.active_workspace_id, agent_id=agent)
        result = control.assets.update_connection(
            control.context,
            agent_id=agent,
            verification_id=proof.id,
            expected_revision_id=before.active_connection_revision_id,
            operation_key=uid(),
        )
        assert result.result["changed"] is False
        assert control.store.get_asset(tenant_id=control.context.active_workspace_id, agent_id=agent) == before
    stale = control.verify(agent=agent)
    changed = control.verify(agent=agent, auth="bearer", action="replace", credential="second-token")
    saved = control.assets.update_connection(
        control.context,
        agent_id=agent,
        verification_id=changed.id,
        expected_revision_id=initial.active_connection_revision_id,
        operation_key="change",
    )
    assert saved.result["changed"] is True
    assert (
        control.assets.update_connection(
            control.context,
            agent_id=agent,
            verification_id=changed.id,
            expected_revision_id=initial.active_connection_revision_id,
            operation_key="change",
        )
        == saved
    )
    with pytest.raises(ExternalAgentConflictError):
        control.assets.update_connection(
            control.context,
            agent_id=agent,
            verification_id=stale.id,
            expected_revision_id=initial.active_connection_revision_id,
            operation_key=uid(),
        )
    verified_count = len(control.gateway.verified)
    with pytest.raises(ExternalAgentConflictError):
        control.assets.verify(
            control.context,
            endpoint="https://control.example.test",
            auth_type="none",
            credential_action="remove",
            credential=None,
            agent_id=agent,
            expected_connection_revision_id=initial.active_connection_revision_id,
        )
    assert len(control.gateway.verified) == verified_count
    proof = control.verify(agent=agent)
    before = control.store.get_asset(tenant_id=control.context.active_workspace_id, agent_id=agent)
    control.assets.update_connection(
        control.context,
        agent_id=agent,
        verification_id=proof.id,
        expected_revision_id=before.active_connection_revision_id,
        operation_key=uid(),
    )
    assert control.assets.detail(control.context, agent)["connection"]["has_credential"] is False
    assert control.gateway.sent == []


@pytest.mark.parametrize(
    ("auth", "action", "credential"),
    [
        ("oauth", "remove", None),
        ("none", "unknown", None),
        ("none", "remove", "unexpected"),
        ("bearer", "keep", None),
        ("bearer", "remove", None),
        ("bearer", "replace", ""),
        ("bearer", "replace", "bad token"),
        ("bearer", "replace", "x" * 8193),
    ],
)
def test_invalid_auth_configuration_cannot_make_a_proof_or_call_the_peer(
    control: ControlPlane, auth: str, action: str, credential: str | None
) -> None:
    with pytest.raises(ExternalAgentInvalidInputError):
        control.verify(auth=auth, action=action, credential=credential)
    with control.database[1]() as session:
        assert session.scalar(select(func.count()).select_from(ExternalAgentVerification)) == 0
    assert control.gateway.verified == []
    assert control.gateway.sent == []


def test_failed_read_auth_never_saves_evidence_and_public_scope_does_not_claim_execution(control: ControlPlane) -> None:
    control.gateway.failure = GatewayError("authentication_failed", "Read-only credential check rejected.")
    with pytest.raises(ExternalAgentVerificationFailedError):
        control.verify(auth="bearer", action="replace", credential="valid-shape")
    with control.database[1]() as session:
        assert session.scalar(select(func.count()).select_from(ExternalAgentVerification)) == 0
    control.gateway.failure = None
    control.gateway.auth_scope = VerificationAuthCheck.PASSED_FOR_READ_ENDPOINT
    proof = control.verify(auth="bearer", action="replace", credential="valid-shape")
    assert proof.auth_check == "passed_for_read_endpoint"
    assert len(control.gateway.verified) == 2
    assert control.gateway.sent == []
    with pytest.raises(ExternalAgentInvalidInputError):
        control.assets.verify(
            control.context,
            endpoint="https://control.example.test",
            auth_type="none",
            credential_action="remove",
            credential=None,
            agent_id=None,
            expected_connection_revision_id=uid(),
        )


@pytest.mark.parametrize("role", [TenantAccountRole.OWNER, TenantAccountRole.ADMIN])
def test_managers_metadata_noop_actual_reset_switches_and_delete_are_persisted(
    control: ControlPlane, role: TenantAccountRole
) -> None:
    control.role(role)
    created = control.create(
        metadata={"name": "Managed", "description": "", "role": "Reviewer", "icon_type": "emoji", "icon": "A"}
    )
    agent = created.resource_id
    before = control.store.get_asset(tenant_id=control.context.active_workspace_id, agent_id=agent)
    same = control.assets.update_info(
        control.context, agent_id=agent, expected_revision=before.metadata_revision, changes={"description": ""}
    )
    assert control.store.get_asset(tenant_id=control.context.active_workspace_id, agent_id=agent) == before
    assert asdict(same) == control.assets.detail(control.context, agent)["asset"]
    edited = control.assets.update_info(
        control.context,
        agent_id=agent,
        expected_revision=before.metadata_revision,
        changes={"role": "Changed", "icon_type": None, "icon": None, "icon_background": None},
    )
    assert edited.test_display_generation == before.test_display_generation + 1
    assert len(control.gateway.verified) == 1
    with pytest.raises(ExternalAgentConflictError):
        control.assets.update_info(
            control.context,
            agent_id=agent,
            expected_revision=before.metadata_revision,
            changes={"description": "Stale"},
        )
    assert not control.assets.set_enabled(control.context, agent, False).enabled
    assert control.assets.set_enabled(control.context, agent, True).enabled
    assert control.assets.set_tracing(control.context, agent, True).tracing_enabled
    assert not control.assets.set_tracing(control.context, agent, False).tracing_enabled
    assert control.assets.references(control.context, agent).apps == ()
    control.assets.delete(control.context, agent)
    with pytest.raises(ExternalAgentNotFoundError):
        control.assets.detail(control.context, agent)
    assert control.assets.operation(control.context, created.id).resource_id == agent
    assert control.gateway.sent == []


@pytest.mark.parametrize("role", [TenantAccountRole.EDITOR, TenantAccountRole.NORMAL, None])
def test_nonmanagers_cannot_mutate_or_verify_but_members_can_list(
    control: ControlPlane, role: TenantAccountRole | None
) -> None:
    control.role(role)
    agent = control.database[3]
    actions: tuple[Callable[[], object], ...] = (
        lambda: control.verify(),
        lambda: control.create(),
        lambda: control.assets.update_info(
            control.context, agent_id=agent, expected_revision=1, changes={"name": "Denied"}
        ),
        lambda: control.assets.update_connection(
            control.context, agent_id=agent, verification_id=uid(), expected_revision_id=uid(), operation_key=uid()
        ),
        lambda: control.assets.set_enabled(control.context, agent, False),
        lambda: control.assets.set_tracing(control.context, agent, False),
        lambda: control.assets.delete(control.context, agent),
        lambda: control.assets.operation(control.context, uid()),
    )
    for action in actions:
        with pytest.raises(ExternalAgentForbiddenError):
            action()
    if role is None:
        with pytest.raises(ExternalAgentForbiddenError):
            control.assets.list(control.context, page=1, limit=20, keyword=None, enabled=None, connected_by_me=False)
    else:
        assert (
            control.assets.list(
                control.context, page=1, limit=20, keyword=None, enabled=None, connected_by_me=False
            ).total
            == 1
        )
    if role == TenantAccountRole.EDITOR:
        assert control.assets.detail(control.context, agent)["asset"]["id"] == agent
    else:
        with pytest.raises(ExternalAgentForbiddenError):
            control.assets.detail(control.context, agent)
    assert control.gateway.verified == []
    assert control.gateway.sent == []


def test_selectors_and_reference_reads_keep_visibility_and_connected_by_actor_scope(control: ControlPlane) -> None:
    agent = control.create().resource_id
    own = control.assets.list(control.context, page=1, limit=20, keyword="Local", enabled=True, connected_by_me=True)
    assert [item.id for item in own.items] == [agent]
    control.access.visibility = frozenset({control.database[3]})
    assert (
        control.assets.list(control.context, page=1, limit=20, keyword=None, enabled=None, connected_by_me=True).items
        == ()
    )
    with pytest.raises(ExternalAgentForbiddenError):
        control.assets.detail(control.context, agent)
    with pytest.raises(ExternalAgentForbiddenError):
        control.assets.references(control.context, agent)
    for page, limit in ((0, 20), (1, 0), (1, 101)):
        with pytest.raises(ExternalAgentInvalidInputError):
            control.assets.list(
                control.context, page=page, limit=limit, keyword=None, enabled=None, connected_by_me=False
            )


@pytest.mark.parametrize(
    "metadata",
    [
        {"endpoint": "https://cannot-change.test"},
        {"name": " "},
        {"name": None},
        {"name": "n" * 256},
        {"description": 1},
        {"description": "d" * 10001},
        {"role": "r" * 256},
        {"icon_type": "unsupported"},
    ],
)
def test_invalid_presentation_cannot_consume_valid_proof(control: ControlPlane, metadata: dict[str, object]) -> None:
    proof = control.verify()
    with pytest.raises(ExternalAgentInvalidInputError):
        control.create(metadata=metadata, proof=proof)
    with control.database[1]() as session:
        assert stored(session, ExternalAgentVerification, proof.id).consumed_at is None
    for key in ("", "k" * 256):
        with pytest.raises(ExternalAgentInvalidInputError):
            control.assets.create(control.context, verification_id=proof.id, metadata={}, operation_key=key)
    assert control.gateway.sent == []


def test_trace_unsupported_and_bearer_keep_without_saved_secret_reject_without_dispatch(control: ControlPlane) -> None:
    agent = control.database[3]
    with pytest.raises(ExternalAgentInvalidInputError):
        control.assets.set_tracing(control.context, agent, True)
    with pytest.raises(ExternalAgentInvalidInputError):
        control.verify(agent=agent, auth="bearer", action="keep")
    assert control.gateway.verified == []
    assert control.gateway.sent == []


@pytest.mark.parametrize("role", [TenantAccountRole.OWNER, TenantAccountRole.ADMIN, TenantAccountRole.EDITOR])
def test_overview_run_while_disabled_is_idempotent_and_pins_exact_generation(
    control: ControlPlane, role: TenantAccountRole
) -> None:
    control.role(role)
    agent = control.database[3]
    with control.database[1].begin() as session:
        stored(session, ExternalAgentHead, agent).enabled = False
    first, repeated = control.start(), control.start()
    assert first.id == repeated.id
    assert first.message_id == repeated.message_id
    assert first.scope.origin == "overview_test"
    assert first.scope.app_id is None
    assert (
        control.tests.result(control.context, agent_id=agent, invocation_id=first.id).metadata["anchor_invocation_id"]
        == first.id
    )
    before_dispatch = control.tests.result(control.context, agent_id=agent, invocation_id=first.id).statistics
    assert before_dispatch.attempt_count == 0
    assert before_dispatch.elapsed_time is before_dispatch.total_tokens is None
    with control.database[1]() as session:
        assert session.scalar(select(func.count()).select_from(ExternalAgentInvocation)) == 1
    command(control.database, control.runtime, control.clock, "dispatch")
    assert len(control.gateway.sent) == 1
    dispatched = control.tests.result(control.context, agent_id=agent, invocation_id=first.id).statistics
    assert dispatched.attempt_count == dispatched.token_reporting_denominator == 1
    assert dispatched.token_reporting_numerator == 0
    assert dispatched.total_tokens is None
    canceled = control.tests.cancel(control.context, agent_id=agent, invocation_id=first.id)
    assert canceled.id == first.id
    assert canceled.cancel_state == CancelState.REQUESTED


def test_test_result_url_actor_and_generation_cannot_retarget_other_work(control: ControlPlane) -> None:
    agent = control.database[3]
    first = control.start()
    other = control.create().resource_id
    for read in (control.tests.result, control.tests.cancel):
        with pytest.raises(ExternalAgentNotFoundError):
            read(control.context, agent_id=other, invocation_id=first.id)
    previous = control.store.get_asset(tenant_id=control.context.active_workspace_id, agent_id=agent)
    control.assets.update_info(
        control.context,
        agent_id=agent,
        expected_revision=previous.metadata_revision,
        changes={"description": "Real edit"},
    )
    with pytest.raises(ExternalAgentConflictError):
        control.tests.result(control.context, agent_id=agent, invocation_id=first.id)
    with pytest.raises(ExternalAgentConflictError):
        control.start()
    second = control.start(generation=2)
    assert second.id != first.id
    exact = control.tests.cancel(control.context, agent_id=agent, invocation_id=first.id)
    assert exact.id == first.id
    assert exact.local_state == LocalState.STOPPED
    assert control.tests.result(control.context, agent_id=agent, invocation_id=second.id).state == LocalState.WAITING
    assert control.gateway.sent == []


def test_overview_omitted_outputs_freezes_its_file_mode_separately_from_explicit_text(control: ControlPlane) -> None:
    default = control.start(outputs=None)
    assert control.start(outputs=None) == default
    assert default.job[OVERVIEW_TEST_FILE_RESULTS] is True
    with pytest.raises(RuntimeConflictError):
        control.start()
    explicit = control.start(key="explicit")
    assert explicit.job[OVERVIEW_TEST_FILE_RESULTS] is False
    assert default.declared_outputs == explicit.declared_outputs


def test_statistics_follows_confirmed_cancel_retry_and_freezes_terminal_duration(control: ControlPlane) -> None:
    """Actual commands create the retry; statistics neither dispatch nor sum Trace steps."""
    agent = control.database[3]
    first = control.tests.start(
        control.context,
        agent_id=agent,
        page_session_id="page",
        expected_generation=1,
        idempotency_key="retry-statistics",
        task_text="Task",
        input_lease_ids=(),
        outputs=(OutputField(name="text", kind=OutputFieldKind.STRING),),
        policy=WaitPolicy(wait_seconds=60, on_timeout=TimeoutPolicy.CANCEL_AND_RETRY),
    )
    command(control.database, control.runtime, control.clock, "dispatch")
    control.clock.value += timedelta(seconds=60)
    command(control.database, control.runtime, control.clock, "deadline")
    command(control.database, control.runtime, control.clock, "cancel")
    assert len(control.gateway.sent) == 1
    control.gateway.state = "canceled"
    control.clock.value += timedelta(seconds=6)
    command(control.database, control.runtime, control.clock, "poll")
    pending = control.tests.result(control.context, agent_id=agent, invocation_id=first.id)
    assert pending.state == LocalState.RETRY_PENDING
    assert pending.statistics.attempt_count == 1
    assert pending.statistics.elapsed_time == 66
    control.clock.value += timedelta(seconds=5)
    command(control.database, control.runtime, control.clock, "retry")
    control.gateway.direct = True
    command(control.database, control.runtime, control.clock, "dispatch")
    result = control.tests.result(control.context, agent_id=agent, invocation_id=first.id)
    assert result.invocation_id != first.id
    assert result.metadata["anchor_invocation_id"] == first.id
    assert result.state == LocalState.SUCCEEDED
    assert result.statistics.attempt_count == result.statistics.token_reporting_denominator == 2
    assert result.statistics.elapsed_time == 71
    assert result.statistics.total_tokens is None
    assert len(control.gateway.sent) == 2
    control.clock.value += timedelta(seconds=60)
    assert control.tests.result(control.context, agent_id=agent, invocation_id=first.id).statistics == result.statistics
    assert len(control.gateway.sent) == 2


@pytest.mark.parametrize("role", [TenantAccountRole.NORMAL, None])
def test_overview_non_test_roles_cannot_upload_run_read_clear_or_cancel(
    control: ControlPlane, role: TenantAccountRole | None
) -> None:
    control.role(role)
    agent = control.database[3]
    actions: tuple[Callable[[], object], ...] = (
        lambda: control.start(),
        lambda: control.tests.result(control.context, agent_id=agent, invocation_id=uid()),
        lambda: control.tests.cancel(control.context, agent_id=agent, invocation_id=uid()),
        lambda: control.tests.release_file(control.context, agent_id=agent, lease_id=uid()),
        lambda: control.tests.upload(
            control.context,
            agent_id=agent,
            page_session_id="page",
            blob=FileBlob(filename="f.txt", media_type="text/plain", data=b"bytes"),
        ),
    )
    for action in actions:
        with pytest.raises(ExternalAgentForbiddenError):
            action()
    assert control.uploads.plans == []
    assert control.gateway.sent == []


@pytest.mark.parametrize("page", ["", "has space", "has\nnewline", "p" * 129])
def test_invalid_page_never_creates_upload_intent_or_invocation(control: ControlPlane, page: str) -> None:
    with pytest.raises(ExternalAgentInvalidInputError):
        control.start(page=page)
    with pytest.raises(ExternalAgentInvalidInputError):
        control.tests.upload(
            control.context,
            agent_id=control.database[3],
            page_session_id=page,
            blob=FileBlob(filename="file.txt", media_type="text/plain", data=b"bytes"),
        )
    assert control.uploads.plans == []
    assert control.gateway.sent == []


def test_request_byte_bound_and_display_configuration_fail_before_business_submission(control: ControlPlane) -> None:
    for key, text in (("", "Task"), ("k" * 256, "Task"), ("utf8", "é" * 9)):
        with pytest.raises(ExternalAgentInvalidInputError):
            control.start(key=key, text=text)
    with pytest.raises(ExternalIOError):
        control.tests.start(
            control.context,
            agent_id=control.database[3],
            page_session_id="page",
            expected_generation=1,
            idempotency_key="file-default",
            task_text="Task",
            input_lease_ids=(),
            policy=WaitPolicy(),
            outputs=(
                OutputField(
                    name="report", kind=OutputFieldKind.FILE, has_default=True, default={"upload_file_id": uid()}
                ),
            ),
        )
    control.access.visibility = frozenset()
    with pytest.raises(ExternalAgentForbiddenError):
        control.start()
    assert control.gateway.sent == []


def test_uploaded_and_pasted_inputs_use_owned_lease_metadata_and_clear_idempotently(control: ControlPlane) -> None:
    agent = control.database[3]
    uploaded = control.tests.upload(
        control.context,
        agent_id=agent,
        page_session_id="upload",
        blob=FileBlob(filename="owned.txt", media_type="text/plain", data=b"bytes"),
    )
    assert control.uploads.blobs[uploaded.file_id] == b"bytes"
    control.tests.release_file(control.context, agent_id=agent, lease_id=uploaded.lease_id)
    control.tests.release_file(control.context, agent_id=agent, lease_id=uploaded.lease_id)
    pasted = control.tests.paste_link(
        control.context,
        agent_id=agent,
        page_session_id="paste",
        url="https://files.example.test/allowed.txt",
        filename="copy.txt",
        media_type="text/plain",
    )
    invocation = control.start(page="paste", leases=(pasted.lease_id,))
    assert invocation.parts[1] == {"fileRef": {"file_id": pasted.file_id, "kind": "upload"}}
    control.tests.release_file(control.context, agent_id=agent, lease_id=pasted.lease_id)
    with control.database[1]() as session:
        lease = stored(session, ExternalAgentFileLease, pasted.lease_id)
        assert lease.invocation_id == invocation.id
        assert lease.released_at is None
        assert stored(session, ExternalAgentFileLease, uploaded.lease_id).released_at is not None
    assert control.uploads.fetches == ["https://files.example.test/allowed.txt"]
    assert control.gateway.sent == []


@pytest.mark.parametrize("failure", ["upload", "cleanup", "expiry"])
def test_partial_upload_failure_preserves_durable_cleanup_intent(control: ControlPlane, failure: str) -> None:
    control.uploads.fail_upload = failure != "expiry"
    control.uploads.fail_remove = failure == "cleanup"
    control.uploads.expire_on_upload = failure == "expiry"
    with pytest.raises((OSError, ExternalAgentConflictError)):
        control.tests.upload(
            control.context,
            agent_id=control.database[3],
            page_session_id="page",
            blob=FileBlob(filename="owned.txt", media_type="text/plain", data=b"bytes"),
        )
    with control.database[1]() as session:
        lease = session.scalars(select(ExternalAgentFileLease)).one()
        assert lease.write_state == "aborted"
        assert lease.released_at is not None
        assert lease.storage_key
    assert bool(control.uploads.blobs) is (failure == "cleanup")
    assert control.gateway.sent == []


def test_fetch_failure_and_left_page_cannot_create_or_revive_input_or_business_work(control: ControlPlane) -> None:
    agent = control.database[3]
    control.uploads.fetch_failure = True
    with pytest.raises(ExternalIOError, match="fetch"):
        control.tests.paste_link(
            control.context,
            agent_id=agent,
            page_session_id="page",
            url="https://files.example.test/allowed.txt",
            filename="copy.txt",
            media_type="text/plain",
        )
    assert control.uploads.plans == []
    with control.database[1].begin() as session:
        session.add(
            ExternalAgentDataTombstone(
                id=uid(),
                tenant_id=control.context.active_workspace_id,
                owner_kind="test_page",
                owner_id=sha256(f"{control.context.account_id}:left".encode()).hexdigest(),
                deleted_at=datetime.now(UTC).replace(tzinfo=None),
            )
        )
    with pytest.raises(ExternalAgentConflictError, match="left"):
        control.start(page="left")
    with pytest.raises(ExternalAgentConflictError, match="left"):
        control.tests.upload(
            control.context,
            agent_id=agent,
            page_session_id="left",
            blob=FileBlob(filename="file.txt", media_type="text/plain", data=b"bytes"),
        )
    assert control.uploads.blobs == {}
    assert control.gateway.sent == []


def test_external_agent_create_quota_replay_conflict_outage_and_archive(
    control: ControlPlane,
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
) -> None:
    from models.agent import AgentStatus
    from repositories.app_quota_repository import count_app_quota_resources, set_agent_quota_status
    from services.app_quota_service import AppQuotaService
    from services.entities.feature_entities import FeatureModel, LimitationModel
    from services.errors.app import AppQuotaCheckError
    from services.feature_service import FeatureService

    config_overrides(DEPLOYMENT_EDITION="CLOUD")
    sessions = control.database[1]
    tenant_id = control.context.active_workspace_id
    invalidated: list[str] = []

    assets = ExternalAssetService(
        store=ExternalAssetRepository(session_factory=sessions),
        access=control.access,
        permissions=control.access,
        reference_access=control.access,
        icons=DifyExternalIconURLs(),
        gateway=control.gateway,
        secrets=control.secrets,
        clock=control.clock.now,
        new_id=uid,
        limits=ExternalAgentLimits(),
        resolve_app_quota=AppQuotaService.resolve_quota,
        invalidate_billing_cache=invalidated.append,
    )

    with sessions() as session:
        baseline = count_app_quota_resources(session, tenant_id=tenant_id)
    assert baseline >= 1

    # Allow exactly one additional slot (limit = baseline + 1), even with stale-low Billing size=0.
    monkeypatch.setattr(
        FeatureService,
        "get_features",
        lambda *_args, **_kwargs: FeatureModel(apps=LimitationModel(size=0, limit=baseline + 1)),
    )

    proof_one = assets.verify(
        control.context,
        endpoint="https://agent.example.test",
        auth_type="none",
        credential_action="remove",
        credential=None,
        agent_id=None,
        expected_connection_revision_id=None,
    )
    created = assets.create(
        control.context,
        verification_id=proof_one.id,
        metadata={"name": "Quota External One"},
        operation_key="quota-create-1",
    )
    assert invalidated == [tenant_id]
    with sessions() as session:
        assert count_app_quota_resources(session, tenant_id=tenant_id) == baseline + 1

    # Matching idempotent replay succeeds even though the workspace is now at capacity.
    replayed = assets.create(
        control.context,
        verification_id=proof_one.id,
        metadata={"name": "Quota External One"},
        operation_key="quota-create-1",
    )
    assert replayed.resource_id == created.resource_id

    # A brand-new creation at capacity is rejected without consuming the proof or inserting rows.
    proof_two = assets.verify(
        control.context,
        endpoint="https://agent.example.test",
        auth_type="none",
        credential_action="remove",
        credential=None,
        agent_id=None,
        expected_connection_revision_id=None,
    )
    with pytest.raises(ExternalAgentForbiddenError, match="limit"):
        assets.create(
            control.context,
            verification_id=proof_two.id,
            metadata={"name": "Quota External Two"},
            operation_key="quota-create-2",
        )
    with sessions() as session:
        assert count_app_quota_resources(session, tenant_id=tenant_id) == baseline + 1
        assert stored(session, ExternalAgentVerification, proof_two.id).consumed_at is None

    # During a Billing outage, matching replay still succeeds, fingerprint conflict still reports 409,
    # and a brand-new creation fails closed with AppQuotaCheckError without consuming proof_two.
    def _billing_outage(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("billing unreachable")

    monkeypatch.setattr(FeatureService, "get_features", _billing_outage)
    replayed_during_outage = assets.create(
        control.context,
        verification_id=proof_one.id,
        metadata={"name": "Quota External One"},
        operation_key="quota-create-1",
    )
    assert replayed_during_outage.resource_id == created.resource_id

    with pytest.raises(ExternalAgentIdempotencyConflictError):
        assets.create(
            control.context,
            verification_id=proof_one.id,
            metadata={"name": "Different Name"},
            operation_key="quota-create-1",
        )

    with pytest.raises(AppQuotaCheckError, match="Unable to check the app quota"):
        assets.create(
            control.context,
            verification_id=proof_two.id,
            metadata={"name": "Quota External Two"},
            operation_key="quota-create-2",
        )
    with sessions() as session:
        assert stored(session, ExternalAgentVerification, proof_two.id).consumed_at is None

    with sessions.begin() as session:
        assert set_agent_quota_status(
            session, tenant_id=tenant_id, agent_id=created.resource_id, status=AgentStatus.DISABLED
        )
        assert stored(session, ExternalAgentHead, created.resource_id).enabled
        assert count_app_quota_resources(session, tenant_id=tenant_id) == baseline + 1

    # Archiving the disabled External Agent invalidates Billing cache and frees the slot for proof_two.
    invalidated.clear()
    assets.delete(control.context, created.resource_id)
    assert invalidated == [tenant_id]
    with sessions() as session:
        assert count_app_quota_resources(session, tenant_id=tenant_id) == baseline

    monkeypatch.setattr(
        FeatureService,
        "get_features",
        lambda *_args, **_kwargs: FeatureModel(apps=LimitationModel(size=0, limit=baseline + 1)),
    )
    created_two = assets.create(
        control.context,
        verification_id=proof_two.id,
        metadata={"name": "Quota External Two"},
        operation_key="quota-create-2",
    )
    assert created_two.resource_id != created.resource_id
    with sessions() as session:
        assert count_app_quota_resources(session, tenant_id=tenant_id) == baseline + 1
