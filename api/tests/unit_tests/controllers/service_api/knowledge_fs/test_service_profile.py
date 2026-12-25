"""Service API KnowledgeFS routes: profile admission, operation binding and error contracts."""

from __future__ import annotations

import ast
import inspect
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from inspect import unwrap
from pathlib import Path
from typing import cast
from unittest.mock import Mock

import pytest
from flask import Flask
from flask_restx import Resource
from pydantic import BaseModel
from werkzeug.exceptions import Forbidden, NotFound

from controllers.service_api import service_api_ns
from controllers.service_api.knowledge_fs import resources as service_resources
from controllers.service_api.knowledge_fs.error import (
    KnowledgeFSInvalidCredentialHTTPError,
    KnowledgeFSServiceAccessDeniedHTTPError,
    KnowledgeFSServiceConflictHTTPError,
    KnowledgeFSServiceInvalidRequestHTTPError,
    KnowledgeFSServiceOperationUnavailableHTTPError,
    KnowledgeFSServiceRateLimitHTTPError,
    KnowledgeFSServiceRequestRejectedHTTPError,
    KnowledgeFSServiceRequestTooLargeHTTPError,
    KnowledgeFSServiceResourceNotFoundHTTPError,
    KnowledgeFSServiceUpstreamUnavailableHTTPError,
)
from enums import DeploymentEdition
from models.enums import ApiTokenType
from models.model import ApiToken
from services.knowledge_fs.authorization import KnowledgeFSServiceApiProfile
from services.knowledge_fs.capability_broker import KnowledgeFSIssuedProductCapability
from services.knowledge_fs.product_dto import (
    KnowledgeFSAdmittedQueryRequest,
    KnowledgeFSQueryAdmissionResponse,
    KnowledgeFSQueryCreatePayload,
    KnowledgeFSSpaceCreatePayload,
)
from services.knowledge_fs.product_remote import (
    KnowledgeFSOperationUnavailableError,
    KnowledgeFSProductRequestRejectedError,
    KnowledgeFSProductResourceNotFoundError,
    KnowledgeFSRemoteSSEResponse,
)
from services.knowledge_fs.runtime import KnowledgeFSRuntime
from services.knowledge_fs.service_api_authorization import (
    KnowledgeFSServiceApiAuthorizationError,
    KnowledgeFSServiceApiScopeError,
)
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.controllers.knowledge_fs_controller_fakes import (
    FakeComponent,
    FakeRuntime,
    Recorder,
    invocation,
    narrowed,
    raising,
)

_API_ROOT = Path(__file__).resolve().parents[5]


def _dataset_api_token(tenant_id: str | None = "tenant-1") -> ApiToken:
    api_token = ApiToken()
    api_token.id = "token-1"
    api_token.tenant_id = tenant_id
    api_token.type = ApiTokenType.DATASET
    api_token.token = "dataset-test-key"
    return api_token


def _issued_capability(
    *, token: str, operation_id: str, knowledge_space_id: str = "space-1"
) -> KnowledgeFSIssuedProductCapability:
    return KnowledgeFSIssuedProductCapability(
        token=token,
        expires_at=datetime(2030, 1, 1, tzinfo=UTC),
        operation_id=operation_id,
        knowledge_space_id=knowledge_space_id,
        knowledge_space_revision=1,
        trace_id="trace-1",
    )


def _service_profile(control_space_id: str) -> KnowledgeFSServiceApiProfile:
    return KnowledgeFSServiceApiProfile(
        tenant_id="tenant-1",
        control_space_id=control_space_id,
        api_token_id="token-1",
        principal_id="token-1",
        knowledge_space_id="space-1",
        knowledge_space_revision=1,
        membership_epoch=0,
        space_acl_epoch=0,
        external_access_epoch=0,
        content_policy_revision=0,
    )


class TestKnowledgeFsProductControllersCases:
    @staticmethod
    @pytest.fixture(autouse=True)
    def _enabled_knowledge_fs(config_overrides: Callable[..., None]) -> None:
        config_overrides(
            DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY,
            KNOWLEDGE_FS_ENABLED=True,
            KNOWLEDGE_FS_COMMUNITY_DEV_ENABLED=True,
        )

    @staticmethod
    def test_disabled_knowledge_fs_rejects_service_api_before_token_validation(
        config_overrides: Callable[..., None],
    ) -> None:
        config_overrides(KNOWLEDGE_FS_ENABLED=False)
        handler = inspect.unwrap(
            service_resources.KnowledgeFSServiceSourceProvidersApi.get,
            stop=lambda view: "_service_api_errors.<locals>.decorated" in view.__code__.co_qualname,
        )
        with pytest.raises(NotFound):
            handler(service_resources.KnowledgeFSServiceSourceProvidersApi(), "space-1")

    @staticmethod
    def test_service_api_routes_are_registered() -> None:
        service_urls = {
            url for route in service_api_ns.resources for url in route.urls if url.startswith("/knowledge-fs/")
        }

        assert service_urls == {
            "/knowledge-fs/spaces/<string:control_space_id>/logical-documents",
            "/knowledge-fs/spaces/<string:control_space_id>/logical-documents/<string:document_id>",
            "/knowledge-fs/spaces/<string:control_space_id>/document-references/resolve",
            "/knowledge-fs/spaces/<string:control_space_id>/deletion-jobs/<string:job_id>",
            "/knowledge-fs/spaces/<string:control_space_id>/deletion-jobs/<string:job_id>/retry",
            "/knowledge-fs/spaces/<string:control_space_id>/deletion-batches/<string:batch_id>",
            "/knowledge-fs/spaces/<string:control_space_id>/research-tasks/<string:task_id>/resume",
            "/knowledge-fs/spaces/<string:control_space_id>/background-tasks",
            "/knowledge-fs/spaces/<string:control_space_id>/settings/migrations/<string:migration_id>",
            "/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/sync",
            "/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/crawl-preview",
            "/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/crawl-import",
            "/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/workflow-imports",
            "/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/sync-policy",
            "/knowledge-fs/spaces/<string:control_space_id>/source-connections",
            "/knowledge-fs/spaces/<string:control_space_id>/source-providers",
            "/knowledge-fs/spaces/<string:control_space_id>/query-images",
            "/knowledge-fs/spaces/<string:control_space_id>/source-connections/<string:connection_id>/refresh",
            "/knowledge-fs/spaces/<string:control_space_id>/source-workflows",
            "/knowledge-fs/spaces/<string:control_space_id>/source-workflows/<string:run_id>",
            "/knowledge-fs/spaces/<string:control_space_id>/source-workflows/<string:run_id>/cancel",
            "/knowledge-fs/spaces/<string:control_space_id>/source-workflows/<string:run_id>/retry",
            "/knowledge-fs/spaces/<string:control_space_id>/source-workflows/<string:run_id>/pages",
            "/knowledge-fs/spaces/<string:control_space_id>/source-workflows/<string:run_id>/selection",
            "/knowledge-fs/spaces/<string:control_space_id>/logical-documents/<string:document_id>/processing-tasks",
            "/knowledge-fs/spaces/<string:control_space_id>/logical-documents/<string:document_id>/processing-tasks/<string:task_id>",
            "/knowledge-fs/spaces/<string:control_space_id>/bulk-jobs/<string:job_id>",
            "/knowledge-fs/spaces/<string:control_space_id>/documents",
            "/knowledge-fs/spaces/<string:control_space_id>/documents/<string:document_id>",
            "/knowledge-fs/spaces/<string:control_space_id>/documents/<string:document_id>/outline",
            "/knowledge-fs/spaces/<string:control_space_id>/documents/<string:document_id>/revisions",
            "/knowledge-fs/spaces/<string:control_space_id>/documents/<string:document_id>/revisions/<int:revision>/chunks",
            "/knowledge-fs/spaces/<string:control_space_id>/documents/<string:document_id>/revisions/<int:revision>/chunks/<string:chunk_id>",
            "/knowledge-fs/spaces/<string:control_space_id>/documents/bulk",
            "/knowledge-fs/spaces/<string:control_space_id>/documents/reindex",
            "/knowledge-fs/spaces/<string:control_space_id>/jobs/<string:job_id>",
            "/knowledge-fs/spaces/<string:control_space_id>/jobs/<string:job_id>/retry",
            "/knowledge-fs/spaces/<string:control_space_id>/queries/admission",
            "/knowledge-fs/query-stream",
            "/knowledge-fs/spaces/<string:control_space_id>/research-tasks",
            "/knowledge-fs/spaces/<string:control_space_id>/research-tasks/<string:task_id>",
            "/knowledge-fs/spaces/<string:control_space_id>/research-tasks/<string:task_id>/partials",
            "/knowledge-fs/spaces/<string:control_space_id>/research-tasks/plan",
            "/knowledge-fs/spaces/<string:control_space_id>/settings",
            "/knowledge-fs/spaces/<string:control_space_id>/sources",
            "/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>",
            "/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/crawl",
            "/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/files",
            "/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/import",
            "/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/import-files",
            "/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/pages",
            "/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/test",
            "/knowledge-fs/spaces/<string:control_space_id>/traces",
            "/knowledge-fs/spaces/<string:control_space_id>/traces/<string:trace_id>",
            "/knowledge-fs/spaces/<string:control_space_id>/traces/<string:trace_id>/conflicts",
            "/knowledge-fs/spaces/<string:control_space_id>/traces/<string:trace_id>/evidence",
            "/knowledge-fs/spaces/<string:control_space_id>/traces/<string:trace_id>/missing",
        }

    @staticmethod
    def test_knowledge_fs_request_and_response_schemas_are_registered() -> None:
        assert {
            "KnowledgeFSQueryCreatePayload",
            "KnowledgeFSDocumentListResponse",
            "KnowledgeFSResearchTaskListResponse",
            "KnowledgeFSSettingsPayload",
            "KnowledgeFSSettingsResponse",
            "KnowledgeFSSourceCreatePayload",
            "KnowledgeFSSourceListResponse",
            "KnowledgeFSSourceResponse",
            "KnowledgeFSTraceListResponse",
        }.issubset(service_api_ns.models)

    @staticmethod
    def test_space_create_profile_intent_matches_the_exact_kfs_pending_configuration_shape() -> None:
        payload = KnowledgeFSSpaceCreatePayload.model_validate(
            {
                "name": "Technical space",
                "slug": "technical-space",
                "embedding": {
                    "pluginId": "langgenius/openai",
                    "provider": "openai",
                    "model": "text-embedding-3-small",
                },
                "retrieval": {
                    "defaultMode": "deep",
                    "reasoningModel": {
                        "pluginId": "langgenius/openai",
                        "provider": "openai",
                        "model": "gpt-4.1-mini",
                    },
                    "rerank": {
                        "enabled": True,
                        "model": {
                            "pluginId": "langgenius/cohere",
                            "provider": "cohere",
                            "model": "rerank-v3.5",
                        },
                    },
                    "scoreThreshold": {"enabled": True, "stage": "mode-final", "value": 0.6},
                    "topK": 20,
                },
            }
        )

        assert payload.embedding is not None
        assert payload.embedding is not None
        assert payload.embedding.model_dump(mode="json", by_alias=True) == {
            "pluginId": "langgenius/openai",
            "provider": "openai",
            "model": "text-embedding-3-small",
        }
        assert payload.retrieval is not None
        assert payload.retrieval is not None
        assert payload.retrieval.model_dump(mode="json", by_alias=True) == {
            "defaultMode": "deep",
            "reasoningModel": {
                "pluginId": "langgenius/openai",
                "provider": "openai",
                "model": "gpt-4.1-mini",
            },
            "rerank": {
                "enabled": True,
                "model": {
                    "pluginId": "langgenius/cohere",
                    "provider": "cohere",
                    "model": "rerank-v3.5",
                },
            },
            "scoreThreshold": {"enabled": True, "stage": "mode-final", "value": 0.6},
            "topK": 20,
        }

        with pytest.raises(ValueError, match="retrieval.defaultMode"):
            KnowledgeFSSpaceCreatePayload.model_validate(
                {
                    "name": "Invalid preset",
                    "slug": "invalid-preset",
                    "embedding": {"pluginId": "plugin", "provider": "provider", "model": "embedding"},
                    "retrieval": {
                        "defaultMode": "auto",
                        "reasoningModel": {"pluginId": "plugin", "provider": "provider", "model": "reasoning"},
                        "rerank": {
                            "enabled": True,
                            "model": {"pluginId": "plugin", "provider": "provider", "model": "rerank"},
                        },
                        "scoreThreshold": {"enabled": False, "stage": "mode-final"},
                        "topK": 10,
                    },
                }
            )

    @staticmethod
    def test_space_create_allows_deferred_model_setup_but_rejects_incomplete_fast_profile() -> None:
        payload = KnowledgeFSSpaceCreatePayload.model_validate(
            {
                "name": "Setup later",
                "slug": "setup-later",
            }
        )

        assert payload.embedding is None
        assert payload.retrieval is None

        with pytest.raises(ValueError, match="requires an embedding model"):
            KnowledgeFSSpaceCreatePayload.model_validate(
                {
                    "name": "Incomplete fast profile",
                    "slug": "incomplete-fast-profile",
                    "retrieval": {
                        "defaultMode": "fast",
                        "reasoningModel": {
                            "pluginId": "plugin",
                            "provider": "provider",
                            "model": "reasoning",
                        },
                        "rerank": {
                            "enabled": True,
                            "model": {"pluginId": "plugin", "provider": "provider", "model": "rerank"},
                        },
                        "scoreThreshold": {"enabled": False, "stage": "mode-final"},
                        "topK": 10,
                    },
                }
            )

    @staticmethod
    def test_service_profile_authorizes_the_dataset_key_for_the_route_space(monkeypatch: pytest.MonkeyPatch) -> None:
        profile = KnowledgeFSServiceApiProfile(
            tenant_id="tenant-1",
            control_space_id="control-2",
            api_token_id="token-1",
            principal_id="token-1",
            knowledge_space_id="space-1",
            knowledge_space_revision=1,
            membership_epoch=0,
            space_acl_epoch=0,
            external_access_epoch=0,
            content_policy_revision=0,
        )
        authorization = FakeComponent(authorize=Recorder(profile))
        runtime = FakeRuntime(service_api_authorization=authorization)
        monkeypatch.setattr(service_resources, "validate_and_get_api_token", Recorder(_dataset_api_token()))
        charged: list[str] = []
        services = Mock()
        services.knowledge.check_rate_limit = charged.append
        monkeypatch.setattr("controllers.service_api.wraps.application_services", lambda: services)
        app = Flask(__name__)
        with app.test_request_context(headers={"Authorization": "Bearer dataset-test-key"}):
            result = service_resources._profile(
                runtime,  # type: ignore[arg-type]
                operation_id="listDocuments",
                control_space_id="control-2",
            )

        assert charged == ["tenant-1"]
        assert result is profile
        assert authorization.authorize.calls == [
            invocation(
                api_token_id="token-1",
                tenant_id="tenant-1",
                control_space_id="control-2",
            )
        ]

    @staticmethod
    def test_service_profile_applies_the_knowledge_rate_limit_before_authorizing(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Every KnowledgeFS service route shares the legacy dataset service API rate limit."""
        authorization = FakeComponent(authorize=Recorder())
        runtime = FakeRuntime(service_api_authorization=authorization)
        api_token = _dataset_api_token()
        monkeypatch.setattr(service_resources, "validate_and_get_api_token", Recorder(api_token))
        rate_limit = Recorder(raises=Forbidden("rate limited"))
        monkeypatch.setattr(service_resources, "check_knowledge_rate_limit", rate_limit)

        with pytest.raises(Forbidden, match="rate limited"):
            service_resources._profile(
                runtime,  # type: ignore[arg-type]
                operation_id="listDocuments",
                control_space_id="control-2",
            )

        assert rate_limit.calls == [invocation(api_token)]
        assert authorization.authorize.calls == []

    @staticmethod
    def test_service_profile_rejects_a_dataset_key_without_a_workspace(monkeypatch: pytest.MonkeyPatch) -> None:
        authorization = FakeComponent(authorize=Recorder())
        runtime = FakeRuntime(service_api_authorization=authorization)
        monkeypatch.setattr(
            service_resources, "validate_and_get_api_token", Recorder(_dataset_api_token(tenant_id=None))
        )

        with pytest.raises(KnowledgeFSServiceApiAuthorizationError, match="not workspace-scoped"):
            service_resources._profile(
                runtime,  # type: ignore[arg-type]
                operation_id="listDocuments",
                control_space_id="control-2",
            )

        assert authorization.authorize.calls == []

    @staticmethod
    def test_product_modules_do_not_import_dify_dataset_or_document_services() -> None:
        paths = [
            *(path for path in _API_ROOT.glob("services/knowledge_fs/*.py") if not path.name.startswith("upgrade_")),
            *_API_ROOT.glob("controllers/console/knowledge_fs/*.py"),
            *_API_ROOT.glob("controllers/service_api/knowledge_fs/*.py"),
        ]
        forbidden_modules = {
            "models.dataset",
            "services.dataset_service",
            "services.document_service",
            "controllers.console.datasets",
            "controllers.service_api.dataset",
        }

        for path in paths:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            imported_modules = set()
            for node in ast.walk(tree):
                if not isinstance(node, ast.ImportFrom) or node.module is None:
                    continue
                # Native vector credentials share the legacy models.dataset module.
                # This bridge may read the tenant binding, never Dataset/Document data.
                if (
                    path == _API_ROOT / "services/knowledge_fs/vector_store.py"
                    and node.module == "models.dataset"
                    and {alias.name for alias in node.names} == {"TidbAuthBinding"}
                ):
                    continue
                imported_modules.add(node.module)
            assert not any(
                module == forbidden or module.startswith(f"{forbidden}.")
                for module in imported_modules
                for forbidden in forbidden_modules
            ), path

    @staticmethod
    def test_service_query_stream_proxy_forwards_only_the_admitted_capability(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        closed: list[str] = []

        def close() -> None:
            closed.append("closed")

        facade = FakeComponent(
            stream_query=Recorder(
                KnowledgeFSRemoteSSEResponse(
                    status_code=200,
                    headers=(
                        ("content-type", "text/event-stream"),
                        ("x-query-run-id", "query-1"),
                    ),
                    chunks=iter((b"event: answer\n", b'data: {"answer":"ok"}\n\n')),
                    close=close,
                )
            )
        )
        monkeypatch.setattr(service_resources, "_runtime", lambda: FakeRuntime(facade=facade))
        app = Flask(__name__)

        with app.test_request_context(
            json={
                "activeDocumentIds": [],
                "activeEntityIds": [],
                "filters": {"documentTypes": ["pdf"], "tags": ["manual"]},
                "knowledgeSpaceId": "space-1",
                "mode": "fast",
                "query": "hello",
            },
            headers={
                "Authorization": "Bearer capability-token",
                "Cookie": "session=must-not-forward",
                "X-Trace-ID": "trace-1",
            },
        ):
            post = inspect.unwrap(service_resources.KnowledgeFSServiceQueryStreamProxyApi.post)
            response = post(service_resources.KnowledgeFSServiceQueryStreamProxyApi())

        assert response.status_code == 200
        assert response.headers["Content-Type"] == "text/event-stream"
        assert response.headers["X-Accel-Buffering"] == "no"
        assert b"".join(response.response) == b'event: answer\ndata: {"answer":"ok"}\n\n'
        assert closed == ["closed"]
        call = facade.stream_query.last_call.kwargs
        assert call["capability_token"] == "capability-token"
        assert call["trace_id"] == "trace-1"
        payload = narrowed(call["payload"], KnowledgeFSAdmittedQueryRequest)
        assert payload.knowledge_space_id == "space-1"
        assert payload.filters is not None
        assert payload.filters.document_types == ["pdf"]
        assert payload.filters.tags == ["manual"]
        assert set(call) == {"capability_token", "trace_id", "payload"}

    @staticmethod
    @pytest.mark.parametrize(
        ("headers", "error_type"),
        [
            ({"X-Trace-ID": "trace-1"}, service_resources.KnowledgeFSInvalidCredentialHTTPError),
            (
                {"Authorization": "Bearer capability-token"},
                service_resources.KnowledgeFSServiceInvalidRequestHTTPError,
            ),
        ],
    )
    def test_service_query_stream_proxy_rejects_invalid_internal_transport_headers(
        headers: dict[str, str],
        error_type: type[Exception],
    ) -> None:
        app = Flask(__name__)

        with app.test_request_context(headers=headers), pytest.raises(error_type):
            service_resources._stream_capability()

    # spec: knowledge-retrieval/pass-filters-through-admission-and-streaming
    @staticmethod
    @pytest.mark.parametrize("filters", [None, {"tags": ["policy"], "documentTypes": ["pdf"]}])
    def test_service_query_admission_uses_broker(
        monkeypatch: pytest.MonkeyPatch, filters: dict[str, list[str]] | None
    ) -> None:
        calls: list[dict[str, object]] = []
        profile = _service_profile("control-1")
        authorization = FakeComponent(authorize=Recorder(profile))

        class Broker:
            def issue_service(self, **kwargs: object) -> KnowledgeFSIssuedProductCapability:
                calls.append(kwargs)
                return _issued_capability(token="service-capability", operation_id="createQuery")

        @dataclass(frozen=True)
        class ServiceRuntime:
            service_api_authorization: FakeComponent
            broker: Broker

        runtime = ServiceRuntime(service_api_authorization=authorization, broker=Broker())
        monkeypatch.setattr(service_resources, "validate_and_get_api_token", Recorder(_dataset_api_token()))
        apply_config_overrides(monkeypatch, SERVICE_API_URL="https://api.dify.test")
        monkeypatch.setattr(service_resources, "_runtime", lambda: runtime)
        charged: list[str] = []
        services = Mock()
        services.knowledge.check_rate_limit = charged.append
        monkeypatch.setattr("controllers.service_api.wraps.application_services", lambda: services)
        app = Flask(__name__)

        with app.test_request_context(
            json={"query": "What changed?", "mode": "fast", **({"filters": filters} if filters is not None else {})},
            headers={"Authorization": "Bearer dataset-test-key"},
        ):
            post = inspect.unwrap(service_resources.KnowledgeFSServiceQueryAdmissionApi.post)
            response = post(service_resources.KnowledgeFSServiceQueryAdmissionApi(), "control-1")

        assert charged == ["tenant-1"]
        assert response["operation_id"] == "createQuery"
        assert response["trace_id"] == "trace-1"
        assert response["request"]["knowledgeSpaceId"] == "space-1"
        if filters is None:
            assert "filters" not in response["request"]
        else:
            assert response["request"]["filters"] == filters
        assert response["url"] == "https://api.dify.test/v1/knowledge-fs/query-stream"
        assert authorization.authorize.calls == [
            invocation(
                api_token_id="token-1",
                tenant_id="tenant-1",
                control_space_id="control-1",
            )
        ]
        assert calls == [{"profile": profile, "operation_id": "createQuery"}]

    @staticmethod
    @pytest.mark.parametrize(
        ("raised", "expected"),
        [
            # An unknown or wrong-kind key is an invalid credential (401).
            (
                KnowledgeFSServiceApiAuthorizationError("bad key"),
                service_resources.KnowledgeFSInvalidCredentialHTTPError,
            ),
            # A real key bound to other knowledge bases is out of scope for this space (403).
            (
                KnowledgeFSServiceApiScopeError("out of scope"),
                service_resources.KnowledgeFSServiceAccessDeniedHTTPError,
            ),
        ],
    )
    def test_service_api_errors_distinguish_unknown_key_from_out_of_scope_key(
        raised: Exception,
        expected: type[Exception],
    ) -> None:
        @service_resources._service_api_errors
        def view() -> None:
            raise raised

        with pytest.raises(expected):
            view()


_RAW_RESULT = object()


def issued_capability() -> KnowledgeFSIssuedProductCapability:
    return KnowledgeFSIssuedProductCapability(
        token="capability-token",
        expires_at=datetime(2026, 7, 21, tzinfo=UTC),
        operation_id="createQuery",
        knowledge_space_id="knowledge-space-1",
        knowledge_space_revision=1,
        trace_id="trace-1",
    )


@dataclass(frozen=True)
class _SettingsUpdateResult:
    """The only field the settings route reads before dumping the facade result."""

    migration: None = None


def _invoke[R](resource_type: type[Resource], handler: Callable[..., R], *args: object) -> R:
    return unwrap(handler)(resource_type(), *args)


# Each case names the public resource, HTTP method, route arguments, and the one
# application boundary that owns the operation. Route-specific identifiers are
# asserted below so accidental delegation to a sibling resource is observable.
_SERVICE_DELEGATION_CASES = (
    (
        service_resources.KnowledgeFSServiceBulkDocumentsApi,
        service_resources.KnowledgeFSServiceBulkDocumentsApi.delete,
        ("space-1",),
        "bulkDeleteDocuments",
        dict[str, object](),
    ),
    (
        service_resources.KnowledgeFSServiceDocumentReindexApi,
        service_resources.KnowledgeFSServiceDocumentReindexApi.post,
        ("space-1",),
        "reindexDocuments",
        dict[str, object](),
    ),
    (
        service_resources.KnowledgeFSServiceDocumentApi,
        service_resources.KnowledgeFSServiceDocumentApi.get,
        ("space-1", "document-1"),
        "getDocument",
        {"resource_id": "document-1", "path_parameters": (("documentId", "document-1"),)},
    ),
    (
        service_resources.KnowledgeFSServiceDocumentApi,
        service_resources.KnowledgeFSServiceDocumentApi.patch,
        ("space-1", "document-1"),
        "updateDocumentMetadata",
        {"resource_id": "document-1", "path_parameters": (("documentId", "document-1"),)},
    ),
    (
        service_resources.KnowledgeFSServiceDocumentApi,
        service_resources.KnowledgeFSServiceDocumentApi.delete,
        ("space-1", "document-1"),
        "deleteDocument",
        {"resource_id": "document-1", "path_parameters": (("documentId", "document-1"),)},
    ),
    (
        service_resources.KnowledgeFSServiceDocumentOutlineApi,
        service_resources.KnowledgeFSServiceDocumentOutlineApi.get,
        ("space-1", "document-1"),
        "getDocumentOutline",
        {"resource_id": "document-1", "path_parameters": (("documentId", "document-1"),)},
    ),
    (
        service_resources.KnowledgeFSServiceDocumentRevisionsApi,
        service_resources.KnowledgeFSServiceDocumentRevisionsApi.get,
        ("space-1", "document-1"),
        "listDocumentRevisions",
        {"resource_id": "document-1", "path_parameters": (("documentId", "document-1"),)},
    ),
    (
        service_resources.KnowledgeFSServiceDocumentChunksApi,
        service_resources.KnowledgeFSServiceDocumentChunksApi.get,
        ("space-1", "document-1", 3),
        "listDocumentChunks",
        {
            "resource_id": "document-1",
            "path_parameters": (("documentId", "document-1"), ("revision", "3")),
        },
    ),
    (
        service_resources.KnowledgeFSServiceDocumentChunkApi,
        service_resources.KnowledgeFSServiceDocumentChunkApi.get,
        ("space-1", "document-1", 3, "chunk-1"),
        "getDocumentChunk",
        {
            "resource_id": "document-1",
            "path_parameters": (("documentId", "document-1"), ("revision", "3"), ("chunkId", "chunk-1")),
        },
    ),
    (
        service_resources.KnowledgeFSServiceCompilationJobApi,
        service_resources.KnowledgeFSServiceCompilationJobApi.get,
        ("space-1", "job-1"),
        "getCompilationJob",
        {"resource_id": "job-1"},
    ),
    (
        service_resources.KnowledgeFSServiceCompilationJobApi,
        service_resources.KnowledgeFSServiceCompilationJobApi.delete,
        ("space-1", "job-1"),
        "cancelCompilationJob",
        {"resource_id": "job-1"},
    ),
    (
        service_resources.KnowledgeFSServiceCompilationJobRetryApi,
        service_resources.KnowledgeFSServiceCompilationJobRetryApi.post,
        ("space-1", "job-1"),
        "retryCompilationJob",
        {"resource_id": "job-1"},
    ),
    (
        service_resources.KnowledgeFSServiceBulkJobApi,
        service_resources.KnowledgeFSServiceBulkJobApi.get,
        ("space-1", "job-1"),
        "getBulkJob",
        {"resource_id": "job-1"},
    ),
    (
        service_resources.KnowledgeFSServiceSourceApi,
        service_resources.KnowledgeFSServiceSourceApi.get,
        ("space-1", "source-1"),
        "getSource",
        {"resource_id": "source-1", "path_parameters": (("sourceId", "source-1"),)},
    ),
    (
        service_resources.KnowledgeFSServiceSourceApi,
        service_resources.KnowledgeFSServiceSourceApi.patch,
        ("space-1", "source-1"),
        "updateSource",
        {"resource_id": "source-1", "path_parameters": (("sourceId", "source-1"),)},
    ),
    (
        service_resources.KnowledgeFSServiceSourceApi,
        service_resources.KnowledgeFSServiceSourceApi.delete,
        ("space-1", "source-1"),
        "deleteSource",
        {"resource_id": "source-1", "path_parameters": (("sourceId", "source-1"),)},
    ),
    (
        service_resources.KnowledgeFSServiceSourceTestApi,
        service_resources.KnowledgeFSServiceSourceTestApi.post,
        ("space-1", "source-1"),
        "testSource",
        {"resource_id": "source-1", "path_parameters": (("sourceId", "source-1"),)},
    ),
    (
        service_resources.KnowledgeFSServiceSourceCrawlApi,
        service_resources.KnowledgeFSServiceSourceCrawlApi.post,
        ("space-1", "source-1"),
        "previewSourceCrawl",
        {"resource_id": "source-1", "path_parameters": (("sourceId", "source-1"),)},
    ),
    (
        service_resources.KnowledgeFSServiceSourcePagesApi,
        service_resources.KnowledgeFSServiceSourcePagesApi.get,
        ("space-1", "source-1"),
        "listSourcePages",
        {"resource_id": "source-1", "path_parameters": (("sourceId", "source-1"),)},
    ),
    (
        service_resources.KnowledgeFSServiceSourcePageImportApi,
        service_resources.KnowledgeFSServiceSourcePageImportApi.post,
        ("space-1", "source-1"),
        "importSourceWorkflow",
        {"resource_id": "source-1", "path_parameters": (("sourceId", "source-1"),)},
    ),
    (
        service_resources.KnowledgeFSServiceSourceFilesApi,
        service_resources.KnowledgeFSServiceSourceFilesApi.get,
        ("space-1", "source-1"),
        "listSourceFiles",
        {"resource_id": "source-1", "path_parameters": (("sourceId", "source-1"),)},
    ),
    (
        service_resources.KnowledgeFSServiceSourceFileImportApi,
        service_resources.KnowledgeFSServiceSourceFileImportApi.post,
        ("space-1", "source-1"),
        "importSourceWorkflow",
        {"resource_id": "source-1", "path_parameters": (("sourceId", "source-1"),)},
    ),
    (
        service_resources.KnowledgeFSServiceResearchTasksApi,
        service_resources.KnowledgeFSServiceResearchTasksApi.post,
        ("space-1",),
        "createResearchTask",
        {"bind_space_in_body": True},
    ),
    (
        service_resources.KnowledgeFSServiceResearchTaskPlanApi,
        service_resources.KnowledgeFSServiceResearchTaskPlanApi.post,
        ("space-1",),
        "planResearchTask",
        {"bind_space_in_body": True},
    ),
    (
        service_resources.KnowledgeFSServiceResearchTaskApi,
        service_resources.KnowledgeFSServiceResearchTaskApi.get,
        ("space-1", "task-1"),
        "getResearchTask",
        {"resource_id": "task-1"},
    ),
    (
        service_resources.KnowledgeFSServiceResearchTaskApi,
        service_resources.KnowledgeFSServiceResearchTaskApi.delete,
        ("space-1", "task-1"),
        "cancelResearchTask",
        {"resource_id": "task-1"},
    ),
    (
        service_resources.KnowledgeFSServiceResearchTaskPartialsApi,
        service_resources.KnowledgeFSServiceResearchTaskPartialsApi.get,
        ("space-1", "task-1"),
        "listResearchTaskPartials",
        {"resource_id": "task-1"},
    ),
    (
        service_resources.KnowledgeFSServiceTraceApi,
        service_resources.KnowledgeFSServiceTraceApi.get,
        ("space-1", "trace-1"),
        "getTrace",
        {"resource_id": "trace-1", "path_parameters": (("traceId", "trace-1"),)},
    ),
    (
        service_resources.KnowledgeFSServiceTraceEvidenceApi,
        service_resources.KnowledgeFSServiceTraceEvidenceApi.get,
        ("space-1", "trace-1"),
        "listTraceEvidence",
        {"resource_id": "trace-1", "path_parameters": (("traceId", "trace-1"),)},
    ),
    (
        service_resources.KnowledgeFSServiceTraceConflictsApi,
        service_resources.KnowledgeFSServiceTraceConflictsApi.get,
        ("space-1", "trace-1"),
        "listTraceConflicts",
        {"resource_id": "trace-1", "path_parameters": (("traceId", "trace-1"),)},
    ),
    (
        service_resources.KnowledgeFSServiceTraceMissingApi,
        service_resources.KnowledgeFSServiceTraceMissingApi.get,
        ("space-1", "trace-1"),
        "listTraceMissing",
        {"resource_id": "trace-1", "path_parameters": (("traceId", "trace-1"),)},
    ),
)


class TestKnowledgeFsResourceDelegationCases:
    @staticmethod
    @pytest.fixture(autouse=True)
    def _enabled_knowledge_fs(config_overrides: Callable[..., None]) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, KNOWLEDGE_FS_ENABLED=True)

    @staticmethod
    def test_service_source_pages_pass_tree_branch_query(monkeypatch: pytest.MonkeyPatch) -> None:
        execute = Recorder(_RAW_RESULT)
        monkeypatch.setattr(service_resources, "_execute_service_operation", execute)
        monkeypatch.setattr(service_resources, "_dump_response", lambda _schema, raw: raw)
        app = Flask(__name__)

        with app.test_request_context("/?view=tree&parentId=repo:FFXN/dify&limit=10"):
            result = _invoke(
                service_resources.KnowledgeFSServiceSourcePagesApi,
                service_resources.KnowledgeFSServiceSourcePagesApi.get,
                "space-1",
                "source-1",
            )

        assert result is _RAW_RESULT
        assert execute.last_call.kwargs["query"] == (
            ("limit", "10"),
            ("parentId", "repo:FFXN/dify"),
            ("view", "tree"),
        )

    @staticmethod
    @pytest.mark.parametrize(
        ("class_name", "method_name", "route_args", "operation_id", "expected_fields"),
        _SERVICE_DELEGATION_CASES,
    )
    def test_service_resources_bind_route_identifiers_to_one_declared_operation(
        monkeypatch: pytest.MonkeyPatch,
        class_name: type[Resource],
        method_name: Callable[..., object],
        route_args: tuple[object, ...],
        operation_id: str,
        expected_fields: dict[str, object],
    ) -> None:
        payload = object()
        execute = Recorder(_RAW_RESULT)
        dump_response = Recorder(effect=lambda schema, raw: (schema.__name__, raw))
        monkeypatch.setattr(service_resources, "_execute_service_operation", execute)
        monkeypatch.setattr(service_resources, "_payload", lambda _: payload)
        monkeypatch.setattr(service_resources, "_idempotency_key", lambda: "idempotency-1")
        monkeypatch.setattr(service_resources, "_query_pairs", lambda _: (("normalized", "true"),))
        monkeypatch.setattr(service_resources, "dump_response", dump_response)
        monkeypatch.setattr(service_resources, "durable_page_import", lambda value: value)
        monkeypatch.setattr(service_resources, "durable_file_import", lambda value: value)
        monkeypatch.setattr(
            service_resources,
            "_deletion_accepted",
            lambda _space, raw: dump_response(service_resources.KnowledgeFSDurableDeletionAcceptedResponse, raw),
        )
        monkeypatch.setattr(
            service_resources,
            "_bulk_deletion_accepted",
            lambda _space, raw: dump_response(service_resources.KnowledgeFSDurableDeletionAcceptedResponse, raw),
        )
        app = Flask(__name__)

        with app.test_request_context("/", method="POST", headers={"Idempotency-Key": "idempotency-1"}):
            _invoke(class_name, method_name, *route_args)

        assert len(execute.calls) == 1
        call_fields = execute.last_call.kwargs
        assert call_fields["control_space_id"] == "space-1"
        assert call_fields["operation_id"] == operation_id
        for field_name, expected in expected_fields.items():
            assert call_fields[field_name] == expected
        if "payload" in call_fields:
            assert call_fields["payload"] is payload
        if "headers" in call_fields:
            assert call_fields["headers"] == (("Idempotency-Key", "idempotency-1"),)
        if "query" in call_fields:
            assert call_fields["query"] == (("normalized", "true"),)
        assert dump_response.last_call.args[1] is _RAW_RESULT

    @staticmethod
    @pytest.mark.parametrize(
        ("class_name", "method_name", "operation_id"),
        [
            (
                service_resources.KnowledgeFSServiceDocumentsApi,
                service_resources.KnowledgeFSServiceDocumentsApi.get,
                "listDocuments",
            ),
            (
                service_resources.KnowledgeFSServiceSettingsApi,
                service_resources.KnowledgeFSServiceSettingsApi.get,
                "getSettings",
            ),
            (
                service_resources.KnowledgeFSServiceSettingsApi,
                service_resources.KnowledgeFSServiceSettingsApi.patch,
                "updateSettings",
            ),
            (
                service_resources.KnowledgeFSServiceSourcesApi,
                service_resources.KnowledgeFSServiceSourcesApi.get,
                "listSources",
            ),
            (
                service_resources.KnowledgeFSServiceSourcesApi,
                service_resources.KnowledgeFSServiceSourcesApi.post,
                "createSource",
            ),
            (
                service_resources.KnowledgeFSServiceResearchTasksApi,
                service_resources.KnowledgeFSServiceResearchTasksApi.get,
                "listResearchTasks",
            ),
            (
                service_resources.KnowledgeFSServiceTracesApi,
                service_resources.KnowledgeFSServiceTracesApi.get,
                "listTraces",
            ),
        ],
    )
    @pytest.mark.parametrize("cursor", [None, "cursor-2"])
    def test_service_credential_routes_validate_profile_before_facade_delegation(
        monkeypatch: pytest.MonkeyPatch,
        class_name: type[Resource],
        method_name: Callable[..., object],
        operation_id: str,
        cursor: str | None,
    ) -> None:
        facade = FakeComponent(
            execute_service=Recorder(_RAW_RESULT),
            update_service_settings=Recorder(_SettingsUpdateResult()),
        )
        runtime = FakeRuntime(facade=facade)
        profile = object()
        validate_profile = Recorder(profile)
        monkeypatch.setattr(service_resources, "_runtime", lambda: runtime)
        monkeypatch.setattr(service_resources, "_profile", validate_profile)
        monkeypatch.setattr(service_resources, "_payload", lambda _: object())
        monkeypatch.setattr(service_resources, "dump_response", lambda schema, raw: (schema.__name__, raw))
        app = Flask(__name__)
        query_string = {"cursor": cursor} if cursor is not None else None

        with app.test_request_context("/", method="POST", query_string=query_string):
            _invoke(class_name, method_name, "space-1")

        assert validate_profile.calls == [invocation(runtime, operation_id=operation_id, control_space_id="space-1")]
        if operation_id == "updateSettings":
            assert facade.update_service_settings.last_call.kwargs["profile"] is profile
            assert facade.execute_service.calls == []
            return
        assert facade.execute_service.last_call.kwargs["profile"] is profile
        assert facade.execute_service.last_call.kwargs["operation_id"] == operation_id
        if "query" in facade.execute_service.last_call.kwargs:
            expected_query = (("limit", "50"),) + ((("cursor", cursor),) if cursor else ())
            assert facade.execute_service.last_call.kwargs["query"] == expected_query

    @staticmethod
    def test_service_query_admission_binds_profile_space_and_payload(monkeypatch: pytest.MonkeyPatch) -> None:
        broker = FakeComponent(issue_service=Recorder(issued_capability()))
        runtime = FakeRuntime(broker=broker)
        profile = object()
        apply_config_overrides(monkeypatch, SERVICE_API_URL="https://api.dify.example")
        monkeypatch.setattr(service_resources, "_runtime", lambda: runtime)
        monkeypatch.setattr(service_resources, "_profile", lambda *_args, **_kwargs: profile)
        monkeypatch.setattr(service_resources, "_payload", lambda _: KnowledgeFSQueryCreatePayload(query="question"))
        monkeypatch.setattr(service_resources, "dump_response", lambda _, response: response)
        app = Flask(__name__)

        with app.test_request_context("/", method="POST"):
            response = _invoke(
                service_resources.KnowledgeFSServiceQueryAdmissionApi,
                service_resources.KnowledgeFSServiceQueryAdmissionApi.post,
                "space-1",
            )

        assert broker.issue_service.calls == [invocation(profile=profile, operation_id="createQuery")]
        response = narrowed(response, KnowledgeFSQueryAdmissionResponse)
        assert response.request.knowledge_space_id == "knowledge-space-1"
        assert response.request.query == "question"
        assert response.url == "https://api.dify.example/v1/knowledge-fs/query-stream"

    @staticmethod
    def test_service_resource_helpers_validate_feature_bearer_headers_and_boolean_queries(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        runtime = FakeRuntime()
        get_runtime = Recorder(runtime)
        apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, KNOWLEDGE_FS_ENABLED=True)
        services = Mock()
        services.knowledge_fs.load_runtime = get_runtime
        monkeypatch.setattr(service_resources, "application_services", lambda: services)
        app = Flask(__name__)

        assert service_resources._runtime() is runtime
        assert get_runtime.calls == [invocation()]

        class Query(BaseModel):
            enabled: bool = True
            disabled: bool = False
            count: int = 2

        query = Query()
        assert service_resources._query_pairs(query) == (
            ("enabled", "true"),
            ("disabled", "false"),
            ("count", "2"),
        )
        with app.test_request_context(
            "/",
            method="POST",
            json={"query": "question"},
            headers={"Authorization": "bEaReR  credential-value  ", "Idempotency-Key": "request-key"},
        ):
            assert service_resources._payload(KnowledgeFSQueryCreatePayload).query == "question"
            assert service_resources._idempotency_key() == "request-key"

        apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
        with pytest.raises(NotFound):
            service_resources._runtime()

        apply_config_overrides(monkeypatch, KNOWLEDGE_FS_COMMUNITY_DEV_ENABLED=True)
        assert service_resources._runtime() is runtime

        apply_config_overrides(monkeypatch, KNOWLEDGE_FS_ENABLED=False)
        with pytest.raises(NotFound):
            service_resources._runtime()

    @staticmethod
    def test_service_error_adapter_maps_every_domain_boundary_to_the_stable_http_contract() -> None:
        from pydantic import ValidationError

        from services.knowledge_fs.product_remote import (
            KnowledgeFSProductRemoteError,
        )
        from services.knowledge_fs.service_api_authorization import KnowledgeFSServiceApiAuthorizationError

        with pytest.raises(ValidationError) as raised_validation:
            KnowledgeFSQueryCreatePayload.model_validate({"query": ""})
        validation_error = raised_validation.value
        mappings = (
            (KnowledgeFSServiceApiAuthorizationError("revoked"), KnowledgeFSInvalidCredentialHTTPError),
            (
                KnowledgeFSOperationUnavailableError("manifest mismatch"),
                KnowledgeFSServiceOperationUnavailableHTTPError,
            ),
            (
                KnowledgeFSProductResourceNotFoundError("missing child"),
                KnowledgeFSServiceResourceNotFoundHTTPError,
            ),
            (KnowledgeFSProductRemoteError("upstream unavailable"), KnowledgeFSServiceUpstreamUnavailableHTTPError),
            (validation_error, KnowledgeFSServiceInvalidRequestHTTPError),
        )

        for domain_error, http_error in mappings:
            guarded = service_resources._service_api_errors(raising(domain_error))

            with pytest.raises(http_error):
                guarded()

        rejected_mappings = (
            (400, KnowledgeFSServiceInvalidRequestHTTPError),
            (403, KnowledgeFSServiceAccessDeniedHTTPError),
            (409, KnowledgeFSServiceConflictHTTPError),
            (413, KnowledgeFSServiceRequestTooLargeHTTPError),
            (422, KnowledgeFSServiceRequestRejectedHTTPError),
            (429, KnowledgeFSServiceRateLimitHTTPError),
        )
        for status, http_error in rejected_mappings:
            guarded = service_resources._service_api_errors(
                raising(KnowledgeFSProductRequestRejectedError(status_code=status))
            )
            with pytest.raises(http_error):
                guarded()

    @staticmethod
    def test_service_profile_hides_unknown_operations_before_dataset_key_authorization(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        authorization = FakeComponent(authorize=Recorder())
        # The profile check must fail before it touches any runtime component but authorization.
        runtime = cast(KnowledgeFSRuntime, FakeRuntime(service_api_authorization=authorization))
        monkeypatch.setattr(service_resources, "product_operation_action", raising(KeyError("unknown")))

        with pytest.raises(KnowledgeFSOperationUnavailableError, match="unknownOperation"):
            service_resources._profile(
                runtime,
                operation_id="unknownOperation",
                control_space_id="space-1",
            )

        assert authorization.authorize.calls == []

    @staticmethod
    def test_service_operation_helper_forwards_the_complete_validated_request(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        profile = object()
        payload = KnowledgeFSQueryCreatePayload(query="question")
        facade = FakeComponent(execute_service=Recorder({"id": "result-1"}))
        runtime = FakeRuntime(facade=facade)
        monkeypatch.setattr(service_resources, "_runtime", lambda: runtime)
        monkeypatch.setattr(service_resources, "_profile", Recorder(profile))

        result = service_resources._execute_service_operation(
            control_space_id="space-1",
            operation_id="createResearchTask",
            payload=payload,
            query=(("cursor", "next"),),
            bind_space_in_body=True,
            resource_id="task-1",
            path_parameters=(("taskId", "task-1"),),
            headers=(("Idempotency-Key", "request-key"),),
        )

        assert result == {"id": "result-1"}
        assert facade.execute_service.calls == [
            invocation(
                profile=profile,
                operation_id="createResearchTask",
                payload=payload,
                query=(("cursor", "next"),),
                bind_space_in_body=True,
                resource_id="task-1",
                path_parameters=(("taskId", "task-1"),),
                headers=(("Idempotency-Key", "request-key"),),
            )
        ]
