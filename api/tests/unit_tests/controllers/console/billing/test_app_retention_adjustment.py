"""Unit tests for the owner-only Console App retention adjustment HTTP controller and hydration."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import UUID

import pytest
from flask import Flask
from sqlalchemy import event
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import NotFound

from controllers.console import flask_admission
from controllers.console.billing.app_retention_adjustment import (
    AppRetentionAdjustmentAlreadyConfirmedHTTPError,
    AppRetentionAdjustmentApi,
    AppRetentionAdjustmentExpiredHTTPError,
    AppRetentionAdjustmentForbiddenHTTPError,
    AppRetentionAdjustmentStaleHTTPError,
    AppRetentionAdjustmentUnavailableHTTPError,
    AppRetentionSelectionInvalidHTTPError,
    AppRetentionSelectionLimitExceededHTTPError,
    ConfirmAppRetentionAdjustmentApi,
    ConfirmAppRetentionAdjustmentPayload,
)
from controllers.console.billing.error import BillingOperationFailedError, BillingUnavailableError
from machinery.context import RequestContext
from models.agent import Agent, AgentKind, AgentScope, AgentSource, AgentStatus
from models.enums import AppStatus, TagType
from models.model import AppMode, Tag, TagBinding
from repositories.app_quota_repository import load_app_retention_candidate_metadata
from services.app_retention_adjustment_service import (
    AppRetentionAdjustmentFeatureDisabledError,
    AppRetentionAdjustmentService,
    AppRetentionAdjustmentView,
    AppRetentionCandidateMetadata,
    AppRetentionCandidateTag,
    AppRetentionCandidateView,
)
from services.billing_client import billing
from tests.helpers.unit.model_factories import make_account, make_app, make_tenant

TENANT_ID = "11111111-1111-1111-1111-111111111111"
OTHER_TENANT_ID = "22222222-2222-2222-2222-222222222222"
ADJUSTMENT_ID = "00000000-0000-0000-0000-000000000010"
APP_ID = "00000000-0000-0000-0000-000000000101"
AGENT_ID = "00000000-0000-0000-0000-000000000201"
MISSING_APP_ID = "00000000-0000-0000-0000-000000000199"
CREATOR_1_ID = "00000000-0000-0000-0000-000000000301"
CREATOR_2_ID = "00000000-0000-0000-0000-000000000302"
DELETED_CREATOR_ID = "00000000-0000-0000-0000-000000000399"
APP_TAG_ID = "00000000-0000-0000-0000-000000000401"
AGENT_TAG_ID = "00000000-0000-0000-0000-000000000402"


def _sample_billing_reply(
    *,
    confirmed: bool = False,
    phase: str | None = "post_downgrade",
) -> billing.AppRetentionAdjustmentReply:
    return billing.AppRetentionAdjustmentReply(
        can_confirm=not confirmed,
        status="confirmed" if confirmed else "open",
        phase=phase,  # type: ignore[arg-type]
        adjustment_id=ADJUSTMENT_ID,
        window_started_at=datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC),
        deadline_at=datetime(2026, 12, 10, 10, 0, 0, tzinfo=UTC),
        confirmed_at=datetime(2026, 12, 5, 10, 0, 0, tzinfo=UTC) if confirmed else None,
        limit=5,
        total_count=2,
        active_count=1,
        disabled_count=1,
        selected_app_ids=[APP_ID],
        selected_agent_ids=[],
        candidates=[
            billing.AppRetentionCandidate(kind="app", id=APP_ID, status="normal", enabled=True),
            billing.AppRetentionCandidate(kind="agent", id=AGENT_ID, status="disabled", enabled=False),
        ],
    )


def _sample_view(*, confirmed: bool = False, phase: str | None = "post_downgrade") -> AppRetentionAdjustmentView:
    return AppRetentionAdjustmentView(
        can_confirm=not confirmed,
        status="confirmed" if confirmed else "open",
        phase=phase,
        adjustment_id=ADJUSTMENT_ID,
        window_started_at=datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC),
        deadline_at=datetime(2026, 12, 10, 10, 0, 0, tzinfo=UTC),
        confirmed_at=datetime(2026, 12, 5, 10, 0, 0, tzinfo=UTC) if confirmed else None,
        limit=5,
        total_count=2,
        active_count=1,
        disabled_count=1,
        selected_app_ids=(APP_ID,),
        selected_agent_ids=(),
        candidates=(
            AppRetentionCandidateView(
                kind="app",
                id=APP_ID,
                name="Workflow App",
                mode="workflow",
                icon_type="emoji",
                icon="🤖",
                icon_background="#FFEAD5",
                status="normal",
                enabled=True,
                last_run_at=datetime(2026, 12, 2, 10, 0, 0, tzinfo=UTC),
                updated_at=datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC),
                created_at=datetime(2026, 11, 1, 10, 0, 0, tzinfo=UTC),
                created_by=CREATOR_1_ID,
                author_name="Alice",
                tags=(AppRetentionCandidateTag(id=APP_TAG_ID, name="Core", type="app"),),
            ),
            AppRetentionCandidateView(
                kind="agent",
                id=AGENT_ID,
                name="Roster Agent",
                mode="agent",
                icon_type="emoji",
                icon="✨",
                icon_background=None,
                status="disabled",
                enabled=False,
                last_run_at=None,
                updated_at=datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC),
                created_at=datetime(2026, 11, 1, 10, 0, 0, tzinfo=UTC),
                created_by=None,
                author_name=None,
                tags=(),
            ),
        ),
    )


class TestAppRetentionAdjustmentController:
    @pytest.fixture
    def app(self) -> Flask:
        app = Flask(__name__)
        app.config["TESTING"] = True
        return app

    @pytest.fixture
    def request_context(self) -> RequestContext:
        return RequestContext(
            request_id="req-1",
            trace_id="trace-1",
            account_id="owner-1",
            active_workspace_id=TENANT_ID,
        )

    @pytest.fixture
    def service(self) -> MagicMock:
        return MagicMock()

    @pytest.fixture(autouse=True)
    def mock_application_services(self, service: MagicMock) -> Iterator[None]:
        with patch(
            "controllers.console.billing.app_retention_adjustment.application_services",
            return_value=SimpleNamespace(app_retention_adjustment=service),
        ):
            yield

    def test_get_returns_serialized_adjustment_and_preset_ordered_candidates(
        self,
        app: Flask,
        request_context: RequestContext,
        service: MagicMock,
    ) -> None:
        service.get_adjustment.return_value = _sample_view()
        resource = AppRetentionAdjustmentApi()
        method = unwrap(resource.get)

        with app.test_request_context("/billing/app-retention-adjustment"):
            result = method(resource, request_context)

        service.get_adjustment.assert_called_once_with(request_context)
        assert result["can_confirm"] is True
        assert result["status"] == "open"
        assert result["phase"] == "post_downgrade"
        assert result["adjustment_id"] == ADJUSTMENT_ID
        assert result["deadline_at"] == "2026-12-10T10:00:00Z"
        assert result["selected_app_ids"] == [APP_ID]
        assert result["selected_agent_ids"] == []
        assert len(result["candidates"]) == 2
        assert result["candidates"][0]["kind"] == "app"
        assert result["candidates"][0]["name"] == "Workflow App"
        assert result["candidates"][0]["status"] == "normal"
        assert result["candidates"][0]["enabled"] is True
        assert result["candidates"][0]["created_by"] == CREATOR_1_ID
        assert result["candidates"][0]["author_name"] == "Alice"
        assert result["candidates"][0]["tags"] == [{"id": APP_TAG_ID, "name": "Core", "type": "app"}]
        assert result["candidates"][1]["kind"] == "agent"
        assert result["candidates"][1]["name"] == "Roster Agent"
        assert result["candidates"][1]["status"] == "disabled"
        assert result["candidates"][1]["enabled"] is False
        assert result["candidates"][1]["created_by"] is None
        assert result["candidates"][1]["author_name"] is None
        assert result["candidates"][1]["tags"] == []

    def test_get_maps_forbidden_and_not_found(
        self,
        app: Flask,
        request_context: RequestContext,
        service: MagicMock,
    ) -> None:
        resource = AppRetentionAdjustmentApi()
        method = unwrap(resource.get)

        service.get_adjustment.side_effect = billing.BillingAppRetentionAdjustmentUpstreamError(
            "forbidden", status_code=403, reason="APP_RETENTION_ADJUSTMENT_FORBIDDEN"
        )
        with app.test_request_context("/billing/app-retention-adjustment"):
            with pytest.raises(AppRetentionAdjustmentForbiddenHTTPError):
                method(resource, request_context)

        service.get_adjustment.side_effect = AppRetentionAdjustmentFeatureDisabledError()
        with app.test_request_context("/billing/app-retention-adjustment"):
            with pytest.raises(NotFound):
                method(resource, request_context)

    def test_post_confirm_forwards_uuids_and_returns_confirmed_view(
        self,
        app: Flask,
        request_context: RequestContext,
        service: MagicMock,
    ) -> None:
        service.confirm_adjustment.return_value = _sample_view(confirmed=True)
        resource = ConfirmAppRetentionAdjustmentApi()
        method = unwrap(resource.post)
        payload = ConfirmAppRetentionAdjustmentPayload(
            adjustment_id=UUID(ADJUSTMENT_ID),
            app_ids=[UUID(APP_ID)],
            agent_ids=[UUID(AGENT_ID)],
        )

        with app.test_request_context("/billing/app-retention-adjustment/confirm", method="POST"):
            result = method(resource, payload, request_context)

        service.confirm_adjustment.assert_called_once_with(
            request_context,
            adjustment_id=ADJUSTMENT_ID,
            app_ids=[APP_ID],
            agent_ids=[AGENT_ID],
        )
        assert result["can_confirm"] is False
        assert result["status"] == "confirmed"
        assert result["phase"] == "post_downgrade"
        assert result["confirmed_at"] == "2026-12-05T10:00:00Z"
        assert result["candidates"][0]["created_by"] == CREATOR_1_ID
        assert result["candidates"][0]["author_name"] == "Alice"
        assert result["candidates"][0]["tags"] == [{"id": APP_TAG_ID, "name": "Core", "type": "app"}]
        assert result["candidates"][1]["created_by"] is None
        assert result["candidates"][1]["author_name"] is None
        assert result["candidates"][1]["tags"] == []

    @pytest.mark.parametrize(
        ("upstream_error", "http_error"),
        [
            (AppRetentionAdjustmentFeatureDisabledError(), NotFound),
            (
                billing.BillingAppRetentionAdjustmentUpstreamError(
                    "forbidden", status_code=403, reason="APP_RETENTION_ADJUSTMENT_FORBIDDEN"
                ),
                AppRetentionAdjustmentForbiddenHTTPError,
            ),
            (
                billing.BillingAppRetentionAdjustmentUpstreamError(
                    "stale", status_code=409, reason="APP_RETENTION_ADJUSTMENT_STALE"
                ),
                AppRetentionAdjustmentStaleHTTPError,
            ),
            (
                billing.BillingAppRetentionAdjustmentUpstreamError(
                    "confirmed", status_code=409, reason="APP_RETENTION_ADJUSTMENT_ALREADY_CONFIRMED"
                ),
                AppRetentionAdjustmentAlreadyConfirmedHTTPError,
            ),
            (
                billing.BillingAppRetentionAdjustmentUpstreamError(
                    "expired", status_code=409, reason="APP_RETENTION_ADJUSTMENT_EXPIRED"
                ),
                AppRetentionAdjustmentExpiredHTTPError,
            ),
            (
                billing.BillingAppRetentionAdjustmentUpstreamError(
                    "unavailable", status_code=409, reason="APP_RETENTION_ADJUSTMENT_UNAVAILABLE"
                ),
                AppRetentionAdjustmentUnavailableHTTPError,
            ),
            (
                billing.BillingAppRetentionAdjustmentUpstreamError(
                    "invalid", status_code=422, reason="APP_RETENTION_SELECTION_INVALID"
                ),
                AppRetentionSelectionInvalidHTTPError,
            ),
            (
                billing.BillingAppRetentionAdjustmentUpstreamError(
                    "limit", status_code=422, reason="APP_RETENTION_SELECTION_LIMIT_EXCEEDED"
                ),
                AppRetentionSelectionLimitExceededHTTPError,
            ),
            (billing.BillingAppRetentionAdjustmentUpstreamUnavailableError(), BillingUnavailableError),
            (billing.BillingAppRetentionAdjustmentUpstreamInvalidResponseError(), BillingOperationFailedError),
        ],
    )
    def test_post_confirm_maps_billing_errors_to_stable_http_errors(
        self,
        app: Flask,
        request_context: RequestContext,
        service: MagicMock,
        upstream_error: Exception,
        http_error: type[Exception],
    ) -> None:
        service.confirm_adjustment.side_effect = upstream_error
        resource = ConfirmAppRetentionAdjustmentApi()
        method = unwrap(resource.post)
        payload = ConfirmAppRetentionAdjustmentPayload(
            adjustment_id=UUID(ADJUSTMENT_ID),
            app_ids=[UUID(APP_ID)],
            agent_ids=[],
        )

        with app.test_request_context("/billing/app-retention-adjustment/confirm", method="POST"):
            with pytest.raises(http_error):
                method(resource, payload, request_context)


def test_app_retention_adjustment_service_hydrates_in_billing_order_and_invalidates_cache() -> None:
    reply = billing.AppRetentionAdjustmentReply(
        can_confirm=True,
        status="open",
        adjustment_id=ADJUSTMENT_ID,
        window_started_at=datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC),
        deadline_at=datetime(2026, 12, 10, 10, 0, 0, tzinfo=UTC),
        confirmed_at=None,
        limit=5,
        total_count=3,
        active_count=2,
        disabled_count=1,
        selected_app_ids=[APP_ID],
        selected_agent_ids=[AGENT_ID],
        candidates=[
            billing.AppRetentionCandidate(kind="agent", id=AGENT_ID, status="active", enabled=True),
            billing.AppRetentionCandidate(kind="app", id=MISSING_APP_ID, status="disabled", enabled=False),
            billing.AppRetentionCandidate(kind="app", id=APP_ID, status="normal", enabled=True),
        ],
    )
    get_gateway = MagicMock(return_value=reply)
    confirm_gateway = MagicMock(return_value=_sample_billing_reply(confirmed=True))
    invalidate = MagicMock()
    now = datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC)
    metadata_loader = MagicMock(
        return_value={
            ("app", APP_ID): AppRetentionCandidateMetadata(
                name="Workflow App",
                mode="workflow",
                icon_type="emoji",
                icon="🤖",
                icon_background="#FFEAD5",
                last_run_at=now,
                updated_at=now,
                created_at=now,
                created_by=CREATOR_1_ID,
                author_name="Alice",
                tags=(AppRetentionCandidateTag(id=APP_TAG_ID, name="Core", type="app"),),
            ),
            ("agent", AGENT_ID): AppRetentionCandidateMetadata(
                name="Roster Agent",
                mode="agent",
                icon_type="emoji",
                icon="✨",
                icon_background=None,
                last_run_at=None,
                updated_at=now,
                created_at=now,
                created_by=None,
                author_name=None,
                tags=(),
            ),
        }
    )
    context = RequestContext(request_id="req-1", trace_id=None, account_id="owner-1", active_workspace_id=TENANT_ID)

    disabled = AppRetentionAdjustmentService(
        is_enabled=lambda: False,
        get_adjustment=get_gateway,
        confirm_adjustment=confirm_gateway,
        load_candidate_metadata=metadata_loader,
        invalidate_billing_cache=invalidate,
    )
    with pytest.raises(AppRetentionAdjustmentFeatureDisabledError):
        disabled.get_adjustment(context)
    with pytest.raises(AppRetentionAdjustmentFeatureDisabledError):
        disabled.confirm_adjustment(context, adjustment_id=ADJUSTMENT_ID, app_ids=[APP_ID], agent_ids=[])

    enabled = AppRetentionAdjustmentService(
        is_enabled=lambda: True,
        get_adjustment=get_gateway,
        confirm_adjustment=confirm_gateway,
        load_candidate_metadata=metadata_loader,
        invalidate_billing_cache=invalidate,
    )
    view = enabled.get_adjustment(context)
    get_gateway.assert_called_once_with(TENANT_ID, "owner-1")
    # Preserves Billing's order (agent first, app second) and drops concurrently deleted items.
    assert [
        (c.kind, c.id, c.name, c.status, c.enabled, c.created_by, c.author_name, c.tags) for c in view.candidates
    ] == [
        ("agent", AGENT_ID, "Roster Agent", "active", True, None, None, ()),
        (
            "app",
            APP_ID,
            "Workflow App",
            "normal",
            True,
            CREATOR_1_ID,
            "Alice",
            (AppRetentionCandidateTag(id=APP_TAG_ID, name="Core", type="app"),),
        ),
    ]

    confirmed_view = enabled.confirm_adjustment(context, adjustment_id=ADJUSTMENT_ID, app_ids=[APP_ID], agent_ids=[])
    confirm_gateway.assert_called_once_with(
        tenant_id=TENANT_ID,
        account_id="owner-1",
        adjustment_id=ADJUSTMENT_ID,
        app_ids=[APP_ID],
        agent_ids=[],
    )
    invalidate.assert_called_once_with(TENANT_ID)
    assert confirmed_view.status == "confirmed"
    assert [c.id for c in confirmed_view.candidates] == [APP_ID, AGENT_ID]


def test_load_app_retention_candidate_metadata_batches_apps_and_native_agents(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(make_tenant(tenant_id=TENANT_ID, name="Workspace"))
        session.add(make_account(account_id=CREATOR_1_ID, name="Alice", email="alice@example.com"))
        session.add(make_account(account_id=CREATOR_2_ID, name="Bob", email="bob@example.com"))
        session.add(
            make_app(
                app_id=APP_ID,
                tenant_id=TENANT_ID,
                name="Workflow App",
                mode=AppMode.WORKFLOW,
                status=AppStatus.NORMAL,
                created_by=CREATOR_1_ID,
            )
        )
        session.add(
            Agent(
                id=AGENT_ID,
                tenant_id=TENANT_ID,
                name="Roster Agent",
                scope=AgentScope.ROSTER,
                source=AgentSource.ROSTER,
                agent_kind=AgentKind.DIFY_AGENT,
                status=AgentStatus.DISABLED,
                created_by=CREATOR_2_ID,
            )
        )
        tag_z = Tag(tenant_id=TENANT_ID, type=TagType.APP, name="Zebra", created_by=CREATOR_1_ID)
        tag_a = Tag(tenant_id=TENANT_ID, type=TagType.APP, name="Alpha", created_by=CREATOR_1_ID)
        agent_tag = Tag(tenant_id=TENANT_ID, type=TagType.AGENT, name="Ops", created_by=CREATOR_2_ID)
        session.add_all([tag_z, tag_a, agent_tag])
        session.flush()
        session.add_all(
            [
                TagBinding(tenant_id=TENANT_ID, tag_id=tag_z.id, target_id=APP_ID, created_by=CREATOR_1_ID),
                TagBinding(tenant_id=TENANT_ID, tag_id=tag_a.id, target_id=APP_ID, created_by=CREATOR_1_ID),
                TagBinding(tenant_id=TENANT_ID, tag_id=agent_tag.id, target_id=AGENT_ID, created_by=CREATOR_2_ID),
            ]
        )
        expected_app_tags = (
            AppRetentionCandidateTag(id=tag_a.id, name="Alpha", type="app"),
            AppRetentionCandidateTag(id=tag_z.id, name="Zebra", type="app"),
        )
        expected_agent_tags = (AppRetentionCandidateTag(id=agent_tag.id, name="Ops", type="agent"),)

    loaded = load_app_retention_candidate_metadata(
        sqlite_session_factory,
        tenant_id=TENANT_ID,
        app_ids=[APP_ID, MISSING_APP_ID],
        agent_ids=[AGENT_ID],
    )
    assert set(loaded.keys()) == {("app", APP_ID), ("agent", AGENT_ID)}
    assert loaded[("app", APP_ID)].name == "Workflow App"
    assert loaded[("app", APP_ID)].mode == "workflow"
    assert loaded[("app", APP_ID)].created_by == CREATOR_1_ID
    assert loaded[("app", APP_ID)].author_name == "Alice"
    assert loaded[("app", APP_ID)].tags == expected_app_tags
    assert loaded[("agent", AGENT_ID)].name == "Roster Agent"
    assert loaded[("agent", AGENT_ID)].mode == "agent"
    assert loaded[("agent", AGENT_ID)].created_by == CREATOR_2_ID
    assert loaded[("agent", AGENT_ID)].author_name == "Bob"
    assert loaded[("agent", AGENT_ID)].tags == expected_agent_tags


def test_load_app_retention_candidate_metadata_isolates_tag_pools_and_tenants(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(make_tenant(tenant_id=TENANT_ID, name="Workspace"))
        session.add(make_tenant(tenant_id=OTHER_TENANT_ID, name="Other Workspace"))
        session.add(
            make_app(
                app_id=APP_ID,
                tenant_id=TENANT_ID,
                name="Workflow App",
                mode=AppMode.WORKFLOW,
                status=AppStatus.NORMAL,
            )
        )
        session.add(
            Agent(
                id=AGENT_ID,
                tenant_id=TENANT_ID,
                name="Roster Agent",
                scope=AgentScope.ROSTER,
                source=AgentSource.ROSTER,
                agent_kind=AgentKind.DIFY_AGENT,
                status=AgentStatus.ACTIVE,
            )
        )
        app_tag = Tag(tenant_id=TENANT_ID, type=TagType.APP, name="Studio Tag", created_by=CREATOR_1_ID)
        agent_tag = Tag(tenant_id=TENANT_ID, type=TagType.AGENT, name="Agent Tag", created_by=CREATOR_1_ID)
        foreign_app_tag = Tag(tenant_id=OTHER_TENANT_ID, type=TagType.APP, name="Foreign Tag", created_by=CREATOR_1_ID)
        session.add_all([app_tag, agent_tag, foreign_app_tag])
        session.flush()
        session.add_all(
            [
                # Wrong pool bindings in the same tenant must not leak across App/Agent pools.
                TagBinding(tenant_id=TENANT_ID, tag_id=agent_tag.id, target_id=APP_ID, created_by=CREATOR_1_ID),
                TagBinding(tenant_id=TENANT_ID, tag_id=app_tag.id, target_id=AGENT_ID, created_by=CREATOR_1_ID),
                # Cross-tenant tags or bindings must not leak into this tenant.
                TagBinding(
                    tenant_id=OTHER_TENANT_ID, tag_id=foreign_app_tag.id, target_id=APP_ID, created_by=CREATOR_1_ID
                ),
                TagBinding(tenant_id=TENANT_ID, tag_id=foreign_app_tag.id, target_id=APP_ID, created_by=CREATOR_1_ID),
            ]
        )

    loaded = load_app_retention_candidate_metadata(
        sqlite_session_factory,
        tenant_id=TENANT_ID,
        app_ids=[APP_ID],
        agent_ids=[AGENT_ID],
    )
    assert loaded[("app", APP_ID)].tags == ()
    assert loaded[("agent", AGENT_ID)].tags == ()


def test_load_app_retention_candidate_metadata_handles_missing_tags_and_creators(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(make_tenant(tenant_id=TENANT_ID, name="Workspace"))
        session.add(
            make_app(
                app_id=APP_ID,
                tenant_id=TENANT_ID,
                name="Untagged App",
                mode=AppMode.CHAT,
                status=AppStatus.NORMAL,
                created_by=None,
            )
        )
        session.add(
            Agent(
                id=AGENT_ID,
                tenant_id=TENANT_ID,
                name="Orphan Creator Agent",
                scope=AgentScope.ROSTER,
                source=AgentSource.ROSTER,
                agent_kind=AgentKind.DIFY_AGENT,
                status=AgentStatus.DISABLED,
                created_by=DELETED_CREATOR_ID,
            )
        )

    loaded = load_app_retention_candidate_metadata(
        sqlite_session_factory,
        tenant_id=TENANT_ID,
        app_ids=[APP_ID],
        agent_ids=[AGENT_ID],
    )
    assert loaded[("app", APP_ID)].created_by is None
    assert loaded[("app", APP_ID)].author_name is None
    assert loaded[("app", APP_ID)].tags == ()
    assert loaded[("agent", AGENT_ID)].created_by == DELETED_CREATOR_ID
    assert loaded[("agent", AGENT_ID)].author_name is None
    assert loaded[("agent", AGENT_ID)].tags == ()


def test_load_app_retention_candidate_metadata_uses_constant_query_count(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    app_ids = [f"00000000-0000-0000-0000-00000000100{i}" for i in range(5)]
    agent_ids = [f"00000000-0000-0000-0000-00000000200{i}" for i in range(5)]
    with sqlite_session_factory.begin() as session:
        session.add(make_tenant(tenant_id=TENANT_ID, name="Workspace"))
        session.add(make_account(account_id=CREATOR_1_ID, name="Alice", email="alice@example.com"))
        app_tag = Tag(tenant_id=TENANT_ID, type=TagType.APP, name="Shared App", created_by=CREATOR_1_ID)
        agent_tag = Tag(tenant_id=TENANT_ID, type=TagType.AGENT, name="Shared Agent", created_by=CREATOR_1_ID)
        session.add_all([app_tag, agent_tag])
        session.flush()
        for index, app_id in enumerate(app_ids):
            session.add(
                make_app(
                    app_id=app_id,
                    tenant_id=TENANT_ID,
                    name=f"App {index}",
                    mode=AppMode.WORKFLOW,
                    status=AppStatus.NORMAL,
                    created_by=CREATOR_1_ID,
                )
            )
            session.add(TagBinding(tenant_id=TENANT_ID, tag_id=app_tag.id, target_id=app_id, created_by=CREATOR_1_ID))
        for index, agent_id in enumerate(agent_ids):
            session.add(
                Agent(
                    id=agent_id,
                    tenant_id=TENANT_ID,
                    name=f"Agent {index}",
                    scope=AgentScope.ROSTER,
                    source=AgentSource.ROSTER,
                    agent_kind=AgentKind.DIFY_AGENT,
                    status=AgentStatus.ACTIVE,
                    created_by=CREATOR_1_ID,
                )
            )
            session.add(
                TagBinding(tenant_id=TENANT_ID, tag_id=agent_tag.id, target_id=agent_id, created_by=CREATOR_1_ID)
            )

    statements: list[str] = []
    engine = sqlite_session_factory.kw["bind"]

    def _record_statement(_conn: object, _cursor: object, statement: str, *_args: object) -> None:
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", _record_statement)
    try:
        loaded = load_app_retention_candidate_metadata(
            sqlite_session_factory,
            tenant_id=TENANT_ID,
            app_ids=app_ids,
            agent_ids=agent_ids,
        )
    finally:
        event.remove(engine, "before_cursor_execute", _record_statement)

    assert len(loaded) == len(app_ids) + len(agent_ids)
    assert len(statements) == 5


def test_non_cloud_edition_returns_404_before_role_check(monkeypatch: pytest.MonkeyPatch) -> None:
    app = Flask(__name__)
    app.config["TESTING"] = True
    called = False

    monkeypatch.setattr(flask_admission, "setup_required", lambda fn: fn)
    monkeypatch.setattr(flask_admission, "login_required", lambda fn: fn)
    monkeypatch.setattr(flask_admission, "account_initialization_required", lambda fn: fn)

    @flask_admission.console_account_admission(
        require_feature=lambda: False,
        allowed_roles=frozenset(),
    )
    def gated(_self: object, _context: RequestContext) -> dict[str, bool]:
        nonlocal called
        called = True
        return {"ok": True}

    with app.test_request_context("/billing/app-retention-adjustment"):
        with pytest.raises(NotFound):
            gated(object())

    assert called is False


def test_pre_renewal_phase_serializes_and_skips_billing_cache_invalidation() -> None:
    now = datetime(2027, 2, 15, 10, 0, 0, tzinfo=UTC)
    open_reply = billing.AppRetentionAdjustmentReply(
        can_confirm=True,
        status="open",
        phase="pre_renewal",
        adjustment_id=ADJUSTMENT_ID,
        window_started_at=datetime(2027, 2, 14, 11, 54, 54, tzinfo=UTC),
        deadline_at=datetime(2027, 2, 21, 11, 54, 54, tzinfo=UTC),
        confirmed_at=None,
        limit=200,
        total_count=205,
        active_count=205,
        disabled_count=0,
        selected_app_ids=[APP_ID],
        selected_agent_ids=[AGENT_ID],
        candidates=[
            billing.AppRetentionCandidate(kind="app", id=APP_ID, status="normal", enabled=True),
            billing.AppRetentionCandidate(kind="agent", id=AGENT_ID, status="active", enabled=True),
        ],
    )
    confirmed_reply = open_reply.model_copy(
        update={
            "can_confirm": False,
            "status": "confirmed",
            "confirmed_at": now,
        }
    )
    unavailable_reply = open_reply.model_copy(
        update={
            "can_confirm": False,
            "status": "unavailable",
            "phase": "",
            "adjustment_id": None,
            "window_started_at": None,
            "deadline_at": None,
        }
    )
    metadata_loader = MagicMock(
        return_value={
            ("app", APP_ID): AppRetentionCandidateMetadata(
                name="Workflow App",
                mode="workflow",
                icon_type="emoji",
                icon="🤖",
                icon_background="#FFEAD5",
                last_run_at=now,
                updated_at=now,
                created_at=now,
                created_by=CREATOR_1_ID,
                author_name="Alice",
                tags=(AppRetentionCandidateTag(id=APP_TAG_ID, name="Core", type="app"),),
            ),
            ("agent", AGENT_ID): AppRetentionCandidateMetadata(
                name="Roster Agent",
                mode="agent",
                icon_type="emoji",
                icon="✨",
                icon_background=None,
                last_run_at=None,
                updated_at=now,
                created_at=now,
            ),
        }
    )
    invalidate = MagicMock()
    get_gateway = MagicMock(side_effect=[open_reply, unavailable_reply])
    confirm_gateway = MagicMock(return_value=confirmed_reply)
    service = AppRetentionAdjustmentService(
        is_enabled=lambda: True,
        get_adjustment=get_gateway,
        confirm_adjustment=confirm_gateway,
        load_candidate_metadata=metadata_loader,
        invalidate_billing_cache=invalidate,
    )
    context = RequestContext(request_id="req-pre", trace_id=None, account_id="owner-1", active_workspace_id=TENANT_ID)

    open_view = service.get_adjustment(context)
    assert open_view.phase == "pre_renewal"
    assert open_view.disabled_count == 0
    assert open_view.limit == 200

    confirmed_view = service.confirm_adjustment(
        context,
        adjustment_id=ADJUSTMENT_ID,
        app_ids=[APP_ID],
        agent_ids=[AGENT_ID],
    )
    assert confirmed_view.phase == "pre_renewal"
    assert confirmed_view.status == "confirmed"
    assert confirmed_view.can_confirm is False
    invalidate.assert_not_called()

    unavailable_view = service.get_adjustment(context)
    assert unavailable_view.phase is None

    app = Flask(__name__)
    app.config["TESTING"] = True
    with patch(
        "controllers.console.billing.app_retention_adjustment.application_services",
        return_value=SimpleNamespace(
            app_retention_adjustment=MagicMock(get_adjustment=MagicMock(return_value=open_view))
        ),
    ):
        resource = AppRetentionAdjustmentApi()
        with app.test_request_context("/billing/app-retention-adjustment"):
            payload = unwrap(resource.get)(resource, context)
    assert payload["phase"] == "pre_renewal"
    assert payload["limit"] == 200
    assert payload["disabled_count"] == 0
