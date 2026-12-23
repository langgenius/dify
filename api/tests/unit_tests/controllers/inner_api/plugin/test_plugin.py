"""
Unit tests for inner_api plugin endpoints

Tests endpoint structure (method existence) for all plugin APIs, plus
handler-level logic tests for representative non-streaming endpoints.
Auth/setup decorators are tested separately in test_auth_wraps.py;
handler tests use inspect.unwrap() to bypass them.
"""

import inspect
from dataclasses import dataclass
from unittest.mock import MagicMock, create_autospec, patch
from urllib.parse import parse_qs, urlsplit

import pytest
from flask import Flask
from sqlalchemy.orm import Session

from controllers.inner_api.plugin import plugin as plugin_module
from controllers.inner_api.plugin.plugin import (
    PluginDownloadFileRequestApi,
    PluginFetchAppInfoApi,
    PluginInvokeAppApi,
    PluginInvokeDatasourceApi,
    PluginInvokeEncryptApi,
    PluginInvokeLLMApi,
    PluginInvokeLLMWithStructuredOutputApi,
    PluginInvokeModerationApi,
    PluginInvokeMultimodalEmbeddingApi,
    PluginInvokeParameterExtractorNodeApi,
    PluginInvokeQuestionClassifierNodeApi,
    PluginInvokeRerankApi,
    PluginInvokeSpeech2TextApi,
    PluginInvokeSummaryApi,
    PluginInvokeTextEmbeddingApi,
    PluginInvokeToolApi,
    PluginInvokeTTSApi,
    PluginModelCatalogApi,
    PluginUploadFileRequestApi,
)
from core.datasource.entities.datasource_entities import DatasourceProviderType
from core.plugin.entities.request import (
    RequestDownloadFileMapping,
    RequestInvokeApp,
    RequestInvokeDatasource,
    RequestInvokeTextEmbedding,
    RequestListModels,
    RequestRequestDownloadFile,
    RequestRequestUploadFile,
)
from core.tools.signature import PluginUploadUserKind, verify_plugin_file_signature
from core.workflow.file_reference import build_file_reference
from graphon.model_runtime.entities.model_entities import ModelType
from models import Account, Tenant
from models.enums import EndUserType
from models.model import EndUser
from services.plugin.app_invocation import PluginAppInvocationService
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.model_factories import make_tenant


def _tenant() -> Tenant:
    return make_tenant(tenant_id="tenant-id", name="Test Tenant")


def _user() -> Account:
    user = Account(name="Test User", email="user@example.com")
    user.id = "user-id"
    return user


@dataclass(frozen=True, slots=True)
class _ApplicationServicesStub:
    plugin_apps: PluginAppInvocationService


def _text_embedding_payload() -> RequestInvokeTextEmbedding:
    return RequestInvokeTextEmbedding(provider="openai", model="text-embedding-3-small", texts=["hello"])


class TestPluginInvokeLLMApi:
    """Test PluginInvokeLLMApi endpoint structure"""

    @pytest.fixture
    def api_instance(self) -> PluginInvokeLLMApi:
        return PluginInvokeLLMApi()

    def test_has_post_method(self, api_instance: PluginInvokeLLMApi) -> None:
        """Test that endpoint has post method"""
        assert hasattr(api_instance, "post")
        assert callable(api_instance.post)


class TestPluginInvokeLLMWithStructuredOutputApi:
    """Test PluginInvokeLLMWithStructuredOutputApi endpoint"""

    @pytest.fixture
    def api_instance(self) -> PluginInvokeLLMWithStructuredOutputApi:
        return PluginInvokeLLMWithStructuredOutputApi()

    def test_has_post_method(self, api_instance: PluginInvokeLLMWithStructuredOutputApi) -> None:
        assert hasattr(api_instance, "post")
        assert callable(api_instance.post)


class TestPluginInvokeTextEmbeddingApi:
    """Test PluginInvokeTextEmbeddingApi endpoint"""

    @pytest.fixture
    def api_instance(self) -> PluginInvokeTextEmbeddingApi:
        return PluginInvokeTextEmbeddingApi()

    def test_has_post_method(self, api_instance: PluginInvokeTextEmbeddingApi) -> None:
        assert hasattr(api_instance, "post")
        assert callable(api_instance.post)

    @patch("controllers.inner_api.plugin.plugin.PluginModelBackwardsInvocation")
    def test_post_classifies_rate_limit_for_internal_consumers(
        self, mock_invocation: MagicMock, api_instance: PluginInvokeTextEmbeddingApi
    ) -> None:
        mock_invocation.invoke_text_embedding.side_effect = RuntimeError(
            "Connection Error, 429 RESOURCE_EXHAUSTED. Please try again later."
        )
        raw_post = inspect.unwrap(PluginInvokeTextEmbeddingApi.post)

        result = raw_post(
            api_instance,
            user_model=_user(),
            tenant_model=_tenant(),
            payload=_text_embedding_payload(),
        )

        assert result == {
            "data": None,
            "error": "Connection Error, 429 RESOURCE_EXHAUSTED. Please try again later.",
            "error_code": "rate_limited",
            "retryable": True,
            "status": 429,
        }

    @patch("controllers.inner_api.plugin.plugin.PluginModelBackwardsInvocation")
    def test_post_keeps_unknown_failures_non_retryable(
        self, mock_invocation: MagicMock, api_instance: PluginInvokeTextEmbeddingApi
    ) -> None:
        mock_invocation.invoke_text_embedding.side_effect = ValueError("invalid model input")
        raw_post = inspect.unwrap(PluginInvokeTextEmbeddingApi.post)

        result = raw_post(
            api_instance,
            user_model=_user(),
            tenant_model=_tenant(),
            payload=_text_embedding_payload(),
        )

        assert result == {
            "data": None,
            "error": "invalid model input",
            "error_code": "invocation_failed",
            "retryable": False,
        }


class TestPluginInvokeMultimodalEmbeddingApi:
    @pytest.fixture
    def api_instance(self) -> PluginInvokeMultimodalEmbeddingApi:
        return PluginInvokeMultimodalEmbeddingApi()

    def test_has_post_method(self, api_instance: PluginInvokeMultimodalEmbeddingApi) -> None:
        assert hasattr(api_instance, "post")
        assert callable(api_instance.post)


class TestPluginInvokeRerankApi:
    """Test PluginInvokeRerankApi endpoint"""

    @pytest.fixture
    def api_instance(self) -> PluginInvokeRerankApi:
        return PluginInvokeRerankApi()

    def test_has_post_method(self, api_instance: PluginInvokeRerankApi) -> None:
        assert hasattr(api_instance, "post")
        assert callable(api_instance.post)


class TestPluginModelCatalogApi:
    @pytest.fixture
    def api_instance(self) -> PluginModelCatalogApi:
        return PluginModelCatalogApi()

    @patch("controllers.inner_api.plugin.plugin.PluginModelBackwardsInvocation")
    def test_post_lists_models_in_the_resolved_tenant_scope(
        self, mock_invocation: MagicMock, api_instance: PluginModelCatalogApi, app: Flask
    ) -> None:
        mock_invocation.list_models.return_value = {"items": list[object](), "next_offset": None}
        mock_tenant = _tenant()
        mock_user = _user()
        mock_payload = RequestListModels(model_type=ModelType.LLM)

        raw_post = inspect.unwrap(PluginModelCatalogApi.post)
        result = raw_post(
            api_instance,
            user_model=mock_user,
            tenant_model=mock_tenant,
            payload=mock_payload,
        )

        mock_invocation.list_models.assert_called_once_with(
            tenant_id="tenant-id",
            user_id="user-id",
            payload=mock_payload,
        )
        assert result == {"data": {"items": [], "next_offset": None}, "error": ""}


class TestPluginInvokeDatasourceApi:
    @pytest.fixture
    def api_instance(self) -> PluginInvokeDatasourceApi:
        return PluginInvokeDatasourceApi()

    @patch("controllers.inner_api.plugin.plugin.length_prefixed_response")
    @patch("controllers.inner_api.plugin.plugin.PluginDatasourceBackwardsInvocation")
    def test_post_delegates_to_dify_datasource_runtime(
        self,
        mock_invocation: MagicMock,
        mock_length_prefixed_response: MagicMock,
        api_instance: PluginInvokeDatasourceApi,
        app: Flask,
    ) -> None:
        mock_tenant = _tenant()
        mock_user = _user()
        mock_payload = RequestInvokeDatasource(
            tenant_id="tenant-id",
            user_id="user-id",
            provider="langgenius/notion_datasource/notion_datasource",
            datasource="notion_datasource",
            datasource_type=DatasourceProviderType.ONLINE_DOCUMENT,
            credential_id="credential-id",
            operation="get_online_document_pages",
        )
        invocation = object()
        stream = object()
        mock_invocation.invoke.return_value = invocation
        mock_invocation.convert_to_event_stream.return_value = stream
        mock_length_prefixed_response.return_value = "response"

        raw_post = inspect.unwrap(PluginInvokeDatasourceApi.post)
        result = raw_post(
            api_instance,
            user_model=mock_user,
            tenant_model=mock_tenant,
            payload=mock_payload,
        )

        assert result == "response"
        mock_invocation.invoke.assert_called_once_with(
            user_id="user-id",
            tenant=mock_tenant,
            payload=mock_payload,
        )
        mock_invocation.convert_to_event_stream.assert_called_once_with(invocation)
        mock_length_prefixed_response.assert_called_once_with(0xF, stream)


class TestPluginInvokeTTSApi:
    """Test PluginInvokeTTSApi endpoint"""

    @pytest.fixture
    def api_instance(self) -> PluginInvokeTTSApi:
        return PluginInvokeTTSApi()

    def test_has_post_method(self, api_instance: PluginInvokeTTSApi) -> None:
        assert hasattr(api_instance, "post")
        assert callable(api_instance.post)


class TestPluginInvokeSpeech2TextApi:
    """Test PluginInvokeSpeech2TextApi endpoint"""

    @pytest.fixture
    def api_instance(self) -> PluginInvokeSpeech2TextApi:
        return PluginInvokeSpeech2TextApi()

    def test_has_post_method(self, api_instance: PluginInvokeSpeech2TextApi) -> None:
        assert hasattr(api_instance, "post")
        assert callable(api_instance.post)


class TestPluginInvokeModerationApi:
    """Test PluginInvokeModerationApi endpoint"""

    @pytest.fixture
    def api_instance(self) -> PluginInvokeModerationApi:
        return PluginInvokeModerationApi()

    def test_has_post_method(self, api_instance: PluginInvokeModerationApi) -> None:
        assert hasattr(api_instance, "post")
        assert callable(api_instance.post)


class TestPluginInvokeToolApi:
    """Test PluginInvokeToolApi endpoint"""

    @pytest.fixture
    def api_instance(self) -> PluginInvokeToolApi:
        return PluginInvokeToolApi()

    def test_has_post_method(self, api_instance: PluginInvokeToolApi) -> None:
        assert hasattr(api_instance, "post")
        assert callable(api_instance.post)


class TestPluginInvokeParameterExtractorNodeApi:
    """Test PluginInvokeParameterExtractorNodeApi endpoint"""

    @pytest.fixture
    def api_instance(self) -> PluginInvokeParameterExtractorNodeApi:
        return PluginInvokeParameterExtractorNodeApi()

    def test_has_post_method(self, api_instance: PluginInvokeParameterExtractorNodeApi) -> None:
        assert hasattr(api_instance, "post")
        assert callable(api_instance.post)


class TestPluginInvokeQuestionClassifierNodeApi:
    """Test PluginInvokeQuestionClassifierNodeApi endpoint"""

    @pytest.fixture
    def api_instance(self) -> PluginInvokeQuestionClassifierNodeApi:
        return PluginInvokeQuestionClassifierNodeApi()

    def test_has_post_method(self, api_instance: PluginInvokeQuestionClassifierNodeApi) -> None:
        assert hasattr(api_instance, "post")
        assert callable(api_instance.post)


class TestPluginInvokeAppApi:
    """Test PluginInvokeAppApi endpoint"""

    @pytest.fixture
    def api_instance(self) -> PluginInvokeAppApi:
        return PluginInvokeAppApi()

    def test_has_post_method(self, api_instance: PluginInvokeAppApi) -> None:
        assert hasattr(api_instance, "post")
        assert callable(api_instance.post)

    def test_post_uses_composed_app_invocation_service(
        self,
        api_instance: PluginInvokeAppApi,
        app: Flask,
    ) -> None:
        session = create_autospec(Session, instance=True, spec_set=True)
        plugin_apps = create_autospec(PluginAppInvocationService, instance=True, spec_set=True)
        services = _ApplicationServicesStub(plugin_apps=plugin_apps)
        payload = RequestInvokeApp(
            app_id="app-id",
            conversation_id="conversation-id",
            query="query",
            response_mode="streaming",
            inputs={"input": "value"},
            files=[],
        )
        response = {"answer": "ok"}
        event_stream = iter([b"event"])
        encoded_response = object()

        with (
            patch.object(plugin_module, "application_services", return_value=services),
            patch.object(
                plugin_apps,
                "invoke_app",
                return_value=response,
            ) as invoke_app,
            patch.object(
                plugin_module.BaseBackwardsInvocation,
                "convert_to_event_stream",
                return_value=event_stream,
            ) as convert_to_event_stream,
            patch.object(plugin_module, "length_prefixed_response", return_value=encoded_response) as encode,
        ):
            raw_post = inspect.unwrap(PluginInvokeAppApi.post)
            result = raw_post(
                api_instance,
                session=session,
                user_model=_user(),
                tenant_model=_tenant(),
                payload=payload,
            )

        assert result is encoded_response
        assert invoke_app.call_args.kwargs["session"] is session
        assert invoke_app.call_args.kwargs["app_id"] == "app-id"
        assert "knowledge_retrieval" not in invoke_app.call_args.kwargs
        convert_to_event_stream.assert_called_once_with(response)
        encode.assert_called_once_with(0xF, event_stream)


class TestPluginInvokeEncryptApi:
    """Test PluginInvokeEncryptApi endpoint structure and handler logic"""

    @pytest.fixture
    def api_instance(self) -> PluginInvokeEncryptApi:
        return PluginInvokeEncryptApi()

    def test_has_post_method(self, api_instance: PluginInvokeEncryptApi) -> None:
        assert hasattr(api_instance, "post")
        assert callable(api_instance.post)

    @patch("controllers.inner_api.plugin.plugin.PluginEncrypter")
    def test_post_returns_encrypted_data(
        self, mock_encrypter: MagicMock, api_instance: PluginInvokeEncryptApi, app: Flask
    ) -> None:
        """Test that post() delegates to PluginEncrypter and returns model_dump output"""
        # Arrange
        mock_encrypter.invoke_encrypt.return_value = {"encrypted": "data"}
        tenant = _tenant()
        user = _user()
        mock_payload = MagicMock()

        # Act — extract raw post() bypassing all decorators including plugin_data
        raw_post = inspect.unwrap(PluginInvokeEncryptApi.post)
        result = raw_post(api_instance, user_model=user, tenant_model=tenant, payload=mock_payload)

        # Assert
        mock_encrypter.invoke_encrypt.assert_called_once_with(tenant, mock_payload)
        assert result["data"] == {"encrypted": "data"}
        assert result.get("error") == ""

    @patch("controllers.inner_api.plugin.plugin.PluginEncrypter")
    def test_post_returns_error_on_exception(
        self, mock_encrypter: MagicMock, api_instance: PluginInvokeEncryptApi, app: Flask
    ) -> None:
        """Test that post() catches exceptions and returns error response"""
        # Arrange
        mock_encrypter.invoke_encrypt.side_effect = RuntimeError("encrypt failed")
        tenant = _tenant()
        user = _user()
        mock_payload = MagicMock()

        # Act
        raw_post = inspect.unwrap(PluginInvokeEncryptApi.post)
        result = raw_post(api_instance, user_model=user, tenant_model=tenant, payload=mock_payload)

        # Assert
        assert "encrypt failed" in result["error"]


class TestPluginInvokeSummaryApi:
    """Test PluginInvokeSummaryApi endpoint"""

    @pytest.fixture
    def api_instance(self) -> PluginInvokeSummaryApi:
        return PluginInvokeSummaryApi()

    def test_has_post_method(self, api_instance: PluginInvokeSummaryApi) -> None:
        assert hasattr(api_instance, "post")
        assert callable(api_instance.post)


class TestPluginUploadFileRequestApi:
    """Test PluginUploadFileRequestApi endpoint structure and handler logic"""

    @pytest.fixture
    def api_instance(self) -> PluginUploadFileRequestApi:
        return PluginUploadFileRequestApi()

    def test_has_post_method(self, api_instance: PluginUploadFileRequestApi) -> None:
        assert hasattr(api_instance, "post")
        assert callable(api_instance.post)

    @patch("controllers.inner_api.plugin.plugin.get_signed_file_uri_for_plugin")
    def test_post_returns_signed_url(
        self,
        mock_get_uri: MagicMock,
        api_instance: PluginUploadFileRequestApi,
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test that post() generates a signed URL and returns it"""
        # Arrange
        mock_get_uri.return_value = "/files/upload/for-plugin?sign=1"
        apply_config_overrides(monkeypatch, INTERNAL_FILES_URL="http://api:5001")
        tenant = _tenant()
        user = _user()
        mock_payload = MagicMock()
        mock_payload.filename = "test.pdf"
        mock_payload.mimetype = "application/pdf"
        mock_payload.conversation_id = "conversation-id"

        # Act
        raw_post = inspect.unwrap(PluginUploadFileRequestApi.post)
        result = raw_post(api_instance, user_model=user, tenant_model=tenant, payload=mock_payload)

        # Assert
        mock_get_uri.assert_called_once_with(
            filename="test.pdf",
            mimetype="application/pdf",
            tenant_id="tenant-id",
            user_id="user-id",
            conversation_id="conversation-id",
            user_from=None,
        )
        assert result["data"]["url"] == "http://api:5001/files/upload/for-plugin?sign=1"

    def test_appdeploy_upload_url_signs_the_persisted_end_user(
        self, api_instance: PluginUploadFileRequestApi, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        apply_config_overrides(monkeypatch, INTERNAL_FILES_URL="http://api:5001", SECRET_KEY="test-signing-key")
        tenant = _tenant()
        user = EndUser(id="e01811bf-e0fb-4906-8043-9bba57d68d09", tenant_id=tenant.id, type=EndUserType.APP_DEPLOY)
        payload = RequestRequestUploadFile(filename="test.pdf", mimetype="application/pdf")

        raw_post = inspect.unwrap(PluginUploadFileRequestApi.post)
        result = raw_post(api_instance, user_model=user, tenant_model=tenant, payload=payload)
        url = urlsplit(result["data"]["url"])
        query = parse_qs(url.query)

        assert url.path == "/files/upload/for-plugin"
        assert query["user_id"] == [user.id]
        assert query["user_from"] == ["end_user"]
        assert verify_plugin_file_signature(
            filename=payload.filename,
            mimetype=payload.mimetype,
            tenant_id=tenant.id,
            user_id=user.id,
            user_from=PluginUploadUserKind.LEGACY_END_USER,
            timestamp=query["timestamp"][0],
            nonce=query["nonce"][0],
            sign=query["sign"][0],
        )


class TestPluginDownloadFileRequestApi:
    """Test PluginDownloadFileRequestApi endpoint structure and handler logic"""

    @pytest.fixture
    def api_instance(self) -> PluginDownloadFileRequestApi:
        return PluginDownloadFileRequestApi()

    def test_has_post_method(self, api_instance: PluginDownloadFileRequestApi) -> None:
        assert hasattr(api_instance, "post")
        assert callable(api_instance.post)

    @pytest.mark.parametrize(
        ("for_external", "expected_url"),
        [
            (True, "https://files.example.com/files/tools/report.pdf?sign=1"),
            (False, "http://api:5001/files/tools/report.pdf?sign=1"),
        ],
    )
    @patch("controllers.inner_api.plugin.plugin.FileRequestService")
    def test_post_returns_signed_download_url(
        self,
        mock_service_cls: MagicMock,
        api_instance: PluginDownloadFileRequestApi,
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        for_external: bool,
        expected_url: str,
    ) -> None:
        tenant = Tenant(
            name="Plugin Tenant",
            encrypt_public_key=None,
            plan="basic",
            custom_config=None,
        )
        tenant.id = "49a99e46-bc2c-4885-91fa-47615f6192b5"
        sqlite_session.add(tenant)
        sqlite_session.commit()
        mock_service = mock_service_cls.return_value
        mock_service.request_download.return_value = MagicMock(
            filename="report.pdf",
            mime_type="application/pdf",
            size=123,
            download_uri="/files/tools/report.pdf?sign=1",
        )
        apply_config_overrides(
            monkeypatch,
            FILES_URL="https://files.example.com",
            INTERNAL_FILES_URL="http://api:5001",
        )
        mock_payload = MagicMock()
        mock_payload.tenant_id = tenant.id
        mock_payload.user_id = "user-id"
        mock_payload.user_from = "account"
        mock_payload.invoke_from = "debugger"
        mock_payload.for_external = for_external
        reference = build_file_reference(record_id="tool-file-1")
        mock_payload.file.model_dump.return_value = {
            "transfer_method": "tool_file",
            "reference": reference,
        }

        raw_post = inspect.unwrap(PluginDownloadFileRequestApi.post)
        result = raw_post(api_instance, sqlite_session, payload=mock_payload)

        mock_service.request_download.assert_called_once_with(
            tenant_id=tenant.id,
            user_id="user-id",
            user_from="account",
            invoke_from="debugger",
            file_mapping={"transfer_method": "tool_file", "reference": reference},
        )
        assert result["data"] == {
            "filename": "report.pdf",
            "mime_type": "application/pdf",
            "size": 123,
            "download_url": expected_url,
        }

    def test_post_raises_when_tenant_not_found(
        self,
        api_instance: PluginDownloadFileRequestApi,
        sqlite_session: Session,
    ) -> None:
        payload = RequestRequestDownloadFile(
            tenant_id="49a99e46-bc2c-4885-91fa-47615f6192b5",
            user_id="user-id",
            user_from="account",
            invoke_from="debugger",
            for_external=True,
            file=RequestDownloadFileMapping(
                transfer_method="tool_file",
                reference=build_file_reference(record_id="tool-file-1"),
            ),
        )

        raw_post = inspect.unwrap(PluginDownloadFileRequestApi.post)
        with pytest.raises(ValueError, match="tenant not found"):
            raw_post(api_instance, sqlite_session, payload=payload)


class TestPluginFetchAppInfoApi:
    """Test PluginFetchAppInfoApi endpoint structure and handler logic"""

    @pytest.fixture
    def api_instance(self) -> PluginFetchAppInfoApi:
        return PluginFetchAppInfoApi()

    def test_has_post_method(self, api_instance: PluginFetchAppInfoApi) -> None:
        assert hasattr(api_instance, "post")
        assert callable(api_instance.post)

    def test_post_returns_app_info(self, api_instance: PluginFetchAppInfoApi, app: Flask) -> None:
        """Test that post() fetches app info and returns it"""
        # Arrange
        plugin_apps = create_autospec(PluginAppInvocationService, instance=True, spec_set=True)
        services = _ApplicationServicesStub(plugin_apps=plugin_apps)
        tenant = _tenant()
        user = _user()
        mock_payload = MagicMock()
        mock_payload.app_id = "app-123"

        # Act
        with (
            patch.object(plugin_module, "application_services", return_value=services),
            patch.object(
                plugin_apps,
                "fetch_app_info",
                return_value={"app_name": "My App", "mode": "chat"},
            ) as fetch_app_info,
        ):
            raw_post = inspect.unwrap(PluginFetchAppInfoApi.post)
            result = raw_post(api_instance, user_model=user, tenant_model=tenant, payload=mock_payload)

        # Assert
        fetch_app_info.assert_called_once_with("app-123", "tenant-id")
        assert result["data"] == {"app_name": "My App", "mode": "chat"}
