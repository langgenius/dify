"""Unit tests for the plugin inner knowledge retrieval controller."""

import json
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from unittest.mock import Mock, create_autospec, patch

import httpx
import pytest
from flask import Flask
from sqlalchemy import Engine, event
from sqlalchemy.orm import Session, sessionmaker

from controllers.inner_api import bp as inner_api_bp
from extensions.application_services.knowledge import KnowledgeServices
from extensions.ext_application_services import ApplicationServices
from machinery.context import RequestContext
from models.dataset import ExternalKnowledgeApis, ExternalKnowledgeBindings
from repositories.knowledge.external_repository import SQLAlchemyExternalKnowledgeRepository
from repositories.knowledge.retrieval_source_repository import SQLAlchemyRetrievalRepository
from services.auth.resource_access_token_contracts import (
    ResourceAccessTokenForbiddenError,
    ResourceAccessTokenInvalidError,
)
from services.errors.knowledge_retrieval import (
    InnerKnowledgeRetrieveAppNotFoundError,
    InnerKnowledgeRetrieveConfigError,
    InnerKnowledgeRetrieveDatasetTenantMismatchError,
    InnerKnowledgeRetrieveExternalError,
    InnerKnowledgeRetrieveRateLimitError,
)
from services.knowledge.entities.external import ExternalKnowledgeApiSetting
from services.knowledge.entities.inner_retrieval import (
    InnerKnowledgeRetrieveRequest,
    InnerKnowledgeRetrieveResult,
    InnerKnowledgeRetrieveUsage,
)
from services.knowledge.entities.retrieval import Source, SourceMetadata
from services.knowledge.external.adapters import ExternalKnowledgeGateway
from services.knowledge.external.application import ExternalDatasetRetrievalService
from services.knowledge.retrieval.adapters import (
    DataPostProcessorReranker,
    DatasetCandidateRetriever,
    SQLAlchemyInnerKnowledgeRetrievalScope,
)
from services.knowledge.retrieval.application import (
    InnerKnowledgeRetrievalService,
    KnowledgeRetrievalApplicationService,
)
from services.knowledge.retrieval.candidate_search import CandidateSearch
from services.knowledge.retrieval.finalization import KnowledgeRetrievalFinalizer
from services.knowledge.retrieval.metadata_filtering import MetadataFilterPlanner
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.model_factories import make_app, make_dataset, make_document


@dataclass(frozen=True)
class _KnowledgeServices:
    inner_retrieval: InnerKnowledgeRetrievalService


@dataclass(frozen=True)
class _ApplicationServices:
    knowledge: _KnowledgeServices


class _NoLimits:
    def check(
        self,
        workspace_id: str,
        *,
        rate_limit: bool,
        billing_resources: tuple[str, ...],
        require_paid_segments: bool,
    ) -> None:
        pass


class _RecordingAppDeployTokenAuthorizer:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[dict[str, object]] = []

    def authorize_appdeploy_knowledge(self, *, token: str, tenant_id: str, dataset_ids: list[str]) -> None:
        self.calls.append({"token": token, "tenant_id": tenant_id, "dataset_ids": list(dataset_ids)})
        if self.error is not None:
            raise self.error


class _ForbiddenInnerRetrieval:
    def __init__(self) -> None:
        self.called = False

    def retrieve(self, context: RequestContext, request: InnerKnowledgeRetrieveRequest) -> InnerKnowledgeRetrieveResult:
        del context, request
        self.called = True
        raise AssertionError("retrieval must not run")


@pytest.fixture(scope="module")
def _inner_retrieval_app() -> Flask:
    app = Flask(__name__)
    app.config["TESTING"] = True
    app.register_blueprint(inner_api_bp)
    return app


@pytest.fixture
def inner_api_app(
    _inner_retrieval_app: Flask,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> Flask:
    services = create_autospec(ApplicationServices, instance=True)
    services.knowledge = create_autospec(KnowledgeServices, instance=True)
    external_retrieval = ExternalDatasetRetrievalService(
        repository=SQLAlchemyExternalKnowledgeRepository(session_factory=sqlite_session_factory),
        gateway=ExternalKnowledgeGateway(),
    )
    retrieval_repository = SQLAlchemyRetrievalRepository(session_factory=sqlite_session_factory)
    services.knowledge.inner_retrieval = InnerKnowledgeRetrievalService(
        scope=SQLAlchemyInnerKnowledgeRetrievalScope(session_factory=sqlite_session_factory),
        retrieval=KnowledgeRetrievalApplicationService(
            repository=retrieval_repository,
            candidate_search=CandidateSearch(
                internal_retrieval=DatasetCandidateRetriever(),
                external_retrieval=external_retrieval,
                reranker=DataPostProcessorReranker(session_factory=sqlite_session_factory),
            ),
            metadata_filters=MetadataFilterPlanner(repository=retrieval_repository),
            finalizer=KnowledgeRetrievalFinalizer(session_factory=sqlite_session_factory),
            limits=_NoLimits(),
        ),
    )
    monkeypatch.setitem(_inner_retrieval_app.extensions, "application_services", services)
    return _inner_retrieval_app


def _headers(api_key: str | None = "inner-key") -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if api_key is not None:
        headers["X-Inner-Api-Key"] = api_key
    return headers


def _payload() -> dict[str, object]:
    return {
        "caller": {
            "tenant_id": "tenant-1",
            "user_id": "user-1",
            "app_id": "app-1",
            "user_from": "account",
            "invoke_from": "workflow",
        },
        "dataset_ids": ["dataset-1"],
        "query": "reset password",
        "retrieval": {
            "mode": "multiple",
            "top_k": 4,
        },
        "metadata_filtering": {
            "mode": "disabled",
        },
        "attachment_ids": [],
    }


@contextmanager
def _plugin_inner_auth() -> Generator[None]:
    with (
        config_overrides_context(PLUGIN_DAEMON_KEY="plugin-daemon-key", INNER_API_KEY_FOR_PLUGIN="inner-key"),
    ):
        yield


@pytest.mark.parametrize("metadata_mode", ["disabled", "manual"])
@pytest.mark.parametrize("provider_fails", [False, True])
def test_inner_entry_releases_validation_connections_before_external_http(
    inner_api_app: Flask,
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    metadata_mode: str,
    provider_fails: bool,
) -> None:
    dataset = make_dataset(provider="external", indexing_technique="high_quality", enable_api=False)
    dataset.retrieval_model = {"top_k": 4, "score_threshold_enabled": False}
    document = make_document(doc_metadata={"category": "pricing"})
    from models.enums import IndexingStatus

    document.indexing_status = IndexingStatus.COMPLETED
    template = ExternalKnowledgeApis(
        tenant_id="tenant-1",
        name="Provider",
        description="",
        created_by="user-1",
        updated_by="user-1",
        settings=json.dumps({"endpoint": "https://provider.example", "api_key": "secret"}),
    )
    template.id = "template-1"
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                make_app(),
                dataset,
                document,
                template,
                ExternalKnowledgeBindings(
                    tenant_id="tenant-1",
                    dataset_id="dataset-1",
                    external_knowledge_api_id="template-1",
                    external_knowledge_id="knowledge-1",
                    created_by="user-1",
                ),
            ]
        )

    active: set[object] = set()
    connections_during_http: list[int] = []
    app_reads: list[str] = []

    def checkout(_connection: object, record: object, _proxy: object) -> None:
        active.add(record)

    def checkin(_connection: object, record: object) -> None:
        active.discard(record)

    def executed(
        _connection: object,
        _cursor: object,
        statement: str,
        _parameters: object,
        _context: object,
        _executemany: object,
    ) -> None:
        if "FROM apps" in statement:
            app_reads.append(statement)

    def send(request: ExternalKnowledgeApiSetting) -> httpx.Response:
        connections_during_http.append(len(active))
        assert request.params is not None
        assert request.params["knowledge_id"] == "knowledge-1"
        return (
            httpx.Response(502, text="provider failed")
            if provider_fails
            else httpx.Response(
                200,
                json={
                    "records": [{"content": "Pricing information", "title": "Pricing", "score": 0.9, "metadata": {}}]
                },
            )
        )

    monkeypatch.setattr(ExternalKnowledgeGateway, "send_retrieval_request", send)
    event.listen(sqlite_engine, "checkout", checkout)
    event.listen(sqlite_engine, "checkin", checkin)
    event.listen(sqlite_engine, "before_cursor_execute", executed)
    try:
        payload = _payload()
        payload["retrieval"] = {"mode": "multiple", "top_k": 4, "reranking_enable": False}
        payload["metadata_filtering"] = (
            {
                "mode": "manual",
                "conditions": {
                    "logical_operator": "and",
                    "conditions": [{"name": "category", "comparison_operator": "is", "value": "pricing"}],
                },
            }
            if metadata_mode == "manual"
            else {"mode": "disabled"}
        )
        with _plugin_inner_auth():
            response = inner_api_app.test_client().post(
                "/inner/api/knowledge/retrieve", json=payload, headers=_headers()
            )
        assert not active
    finally:
        event.remove(sqlite_engine, "checkout", checkout)
        event.remove(sqlite_engine, "checkin", checkin)
        event.remove(sqlite_engine, "before_cursor_execute", executed)

    assert len(app_reads) == 1
    assert connections_during_http == [0]
    assert response.status_code == 200
    if provider_fails:
        assert response.get_json()["results"] == []
    else:
        assert response.get_json()["results"][0]["content"] == "Pricing information"


class TestInnerKnowledgeRetrieveApi:
    def test_post_returns_404_when_plugin_bridge_is_disabled(self, inner_api_app: Flask) -> None:
        with config_overrides_context(PLUGIN_DAEMON_KEY="", INNER_API_KEY_FOR_PLUGIN="inner-key"):
            response = inner_api_app.test_client().post(
                "/inner/api/knowledge/retrieve", json=_payload(), headers=_headers()
            )
        assert response.status_code == 404

    def test_post_returns_404_when_api_key_missing(self, inner_api_app: Flask) -> None:
        with _plugin_inner_auth():
            response = inner_api_app.test_client().post(
                "/inner/api/knowledge/retrieve",
                json=_payload(),
                headers=_headers(api_key=None),
            )

        assert response.status_code == 404

    def test_post_returns_404_when_api_key_invalid(self, inner_api_app: Flask) -> None:
        with _plugin_inner_auth():
            response = inner_api_app.test_client().post(
                "/inner/api/knowledge/retrieve",
                json=_payload(),
                headers=_headers(api_key="wrong-key"),
            )

        assert response.status_code == 404

    def test_post_returns_400_for_invalid_body(self, inner_api_app: Flask) -> None:
        with _plugin_inner_auth():
            response = inner_api_app.test_client().post(
                "/inner/api/knowledge/retrieve",
                json={"caller": {"tenant_id": "tenant-1"}},
                headers=_headers(),
            )

        assert response.status_code == 400
        assert response.get_json()["code"] == "invalid_request"

    @patch("services.knowledge.retrieval.application.InnerKnowledgeRetrievalService.retrieve")
    def test_post_returns_404_for_service_not_found_error(self, mock_retrieve: Mock, inner_api_app: Flask) -> None:
        mock_retrieve.side_effect = InnerKnowledgeRetrieveAppNotFoundError("app missing")

        with _plugin_inner_auth():
            response = inner_api_app.test_client().post(
                "/inner/api/knowledge/retrieve",
                json=_payload(),
                headers=_headers(),
            )

        assert response.status_code == 404
        assert response.get_json()["code"] == "app_not_found"

    @patch("services.knowledge.retrieval.application.InnerKnowledgeRetrievalService.retrieve")
    def test_post_returns_403_for_service_forbidden_error(self, mock_retrieve: Mock, inner_api_app: Flask) -> None:
        mock_retrieve.side_effect = InnerKnowledgeRetrieveDatasetTenantMismatchError("wrong tenant")

        with _plugin_inner_auth():
            response = inner_api_app.test_client().post(
                "/inner/api/knowledge/retrieve",
                json=_payload(),
                headers=_headers(),
            )

        assert response.status_code == 403
        assert response.get_json()["code"] == "dataset_tenant_mismatch"

    @patch("services.knowledge.retrieval.application.InnerKnowledgeRetrievalService.retrieve")
    def test_post_returns_422_for_retrieval_config_value_error(self, mock_retrieve: Mock, inner_api_app: Flask) -> None:
        mock_retrieve.side_effect = InnerKnowledgeRetrieveConfigError("invalid reranking config")

        with _plugin_inner_auth():
            response = inner_api_app.test_client().post(
                "/inner/api/knowledge/retrieve",
                json=_payload(),
                headers=_headers(),
            )

        assert response.status_code == 422
        assert response.get_json()["code"] == "retrieval_config_invalid"

    @patch("services.knowledge.retrieval.application.InnerKnowledgeRetrievalService.retrieve")
    def test_post_returns_429_for_rate_limit_error(self, mock_retrieve: Mock, inner_api_app: Flask) -> None:
        mock_retrieve.side_effect = InnerKnowledgeRetrieveRateLimitError("knowledge rate limited")

        with _plugin_inner_auth():
            response = inner_api_app.test_client().post(
                "/inner/api/knowledge/retrieve",
                json=_payload(),
                headers=_headers(),
            )

        assert response.status_code == 429
        assert response.get_json()["code"] == "knowledge_rate_limited"

    def test_post_returns_400_for_manual_metadata_without_conditions(self, inner_api_app: Flask) -> None:
        payload = _payload()
        payload["metadata_filtering"] = {"mode": "manual"}

        with _plugin_inner_auth():
            response = inner_api_app.test_client().post(
                "/inner/api/knowledge/retrieve",
                json=payload,
                headers=_headers(),
            )

        assert response.status_code == 400
        assert response.get_json()["code"] == "invalid_request"

    def test_post_returns_400_for_automatic_metadata_without_model_config(self, inner_api_app: Flask) -> None:
        payload = _payload()
        payload["metadata_filtering"] = {"mode": "automatic"}

        with _plugin_inner_auth():
            response = inner_api_app.test_client().post(
                "/inner/api/knowledge/retrieve",
                json=payload,
                headers=_headers(),
            )

        assert response.status_code == 400
        assert response.get_json()["code"] == "invalid_request"

    @patch("services.knowledge.retrieval.application.InnerKnowledgeRetrievalService.retrieve")
    def test_post_returns_502_for_external_knowledge_failure(self, mock_retrieve: Mock, inner_api_app: Flask) -> None:
        mock_retrieve.side_effect = InnerKnowledgeRetrieveExternalError("upstream failed")

        with _plugin_inner_auth():
            response = inner_api_app.test_client().post(
                "/inner/api/knowledge/retrieve",
                json=_payload(),
                headers=_headers(),
            )

        assert response.status_code == 502
        assert response.get_json()["code"] == "external_knowledge_failed"

    @patch("services.knowledge.retrieval.application.InnerKnowledgeRetrievalService.retrieve")
    @pytest.mark.parametrize("trace_id", [None, "trace-context"])
    @pytest.mark.parametrize("enterprise", [False, True])
    def test_post_returns_service_response(
        self,
        mock_retrieve: Mock,
        inner_api_app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        trace_id: str | None,
        enterprise: bool,
    ) -> None:
        module = "controllers.inner_api.knowledge.retrieval" if enterprise else "controllers.inner_api.wraps"
        monkeypatch.setattr(f"{module}.get_request_id", lambda: "request-1")
        monkeypatch.setattr(f"{module}.get_trace_id", lambda: trace_id)
        mock_retrieve.return_value = InnerKnowledgeRetrieveResult(
            results=[
                Source(
                    metadata=SourceMetadata(
                        dataset_id="dataset-1",
                        dataset_name="Docs",
                        document_id="document-1",
                        document_name="FAQ.md",
                        data_source_type="upload_file",
                    ),
                    title="FAQ.md",
                    files=[],
                    content="Reset your password from settings.",
                    summary=None,
                ).model_dump(mode="json")
            ],
            usage=InnerKnowledgeRetrieveUsage(
                prompt_tokens=0,
                completion_tokens=0,
                total_tokens=0,
                prompt_unit_price="0",
                completion_unit_price="0",
                prompt_price_unit="0.001",
                completion_price_unit="0.001",
                prompt_price="0",
                completion_price="0",
                total_price="0",
                currency="USD",
                latency=0,
            ),
        )

        headers = {**_headers(), "X-Trace-Id": "trace-header"}
        path = "/inner/api/knowledge/retrieve"
        if enterprise:
            path = "/inner/api/enterprise/knowledge/retrieve"
            headers.update({"X-Inner-Api-Key": "enterprise-key", "Authorization": "Bearer sk-test"})
            inner_api_app.extensions[
                "application_services"
            ].resource_access_tokens = _RecordingAppDeployTokenAuthorizer()
        with _plugin_inner_auth(), config_overrides_context(INNER_API=True, INNER_API_KEY="enterprise-key"):
            response = inner_api_app.test_client().post(
                path,
                json=_payload(),
                headers=headers,
            )

        assert response.status_code == 200
        if enterprise:
            tokens = inner_api_app.extensions["application_services"].resource_access_tokens
            assert tokens.calls == [{"token": "sk-test", "tenant_id": "tenant-1", "dataset_ids": ["dataset-1"]}]
        context, payload = mock_retrieve.call_args.args
        assert context.request_id == "request-1"
        assert context.trace_id == (trace_id or "trace-header")
        assert context.account_id == ""
        assert context.active_workspace_id == ("tenant-1" if enterprise else "")
        assert context.remote_ip == "127.0.0.1"
        assert payload.caller.app_id == "app-1"
        data = response.get_json()
        assert data["results"][0]["metadata"]["_source"] == "knowledge"
        assert data["results"][0]["title"] == "FAQ.md"
        assert data["usage"]["total_tokens"] == 0


@pytest.mark.parametrize(
    ("key", "authorization", "error", "status"),
    [
        ("inner-key", "Bearer sk-test", None, 401),
        ("enterprise-key", "", None, 401),
        ("enterprise-key", "Basic sk-test", None, 401),
        ("enterprise-key", "Bearer sk-test", ResourceAccessTokenInvalidError(), 401),
        ("enterprise-key", "Bearer sk-test", ResourceAccessTokenForbiddenError("denied"), 403),
    ],
)
def test_enterprise_rejects_before_retrieval(
    inner_api_app: Flask, key: str, authorization: str, error: Exception | None, status: int
) -> None:
    services = inner_api_app.extensions["application_services"]
    tokens = _RecordingAppDeployTokenAuthorizer(error=error)
    retrieval = _ForbiddenInnerRetrieval()
    services.resource_access_tokens = tokens
    services.knowledge.inner_retrieval = retrieval
    with _plugin_inner_auth(), config_overrides_context(INNER_API=True, INNER_API_KEY="enterprise-key"):
        response = inner_api_app.test_client().post(
            "/inner/api/enterprise/knowledge/retrieve",
            json={**_payload(), "dataset_ids": ["one", "two"]},
            headers={**_headers(key), "Authorization": authorization},
        )
    assert response.status_code == status
    if error is not None:
        assert tokens.calls == [{"token": "sk-test", "tenant_id": "tenant-1", "dataset_ids": ["one", "two"]}]
    assert retrieval.called is False
