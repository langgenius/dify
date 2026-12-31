from unittest.mock import MagicMock, patch

import httpx
import pytest

from services.auth.errors import (
    DataSourceApiKeyAuthCredentialValidationError,
    DataSourceApiKeyAuthProviderUnavailableError,
    InvalidDataSourceApiKeyAuthCredentialsError,
)
from services.data_source.auth.jina.jina import JinaAuth
from services.data_source.entities.api_key_auth import DataSourceApiKeyAuthCredentials


def _credentials(
    auth_type: str = "bearer",
    api_key: str = "test_api_key_123",
) -> DataSourceApiKeyAuthCredentials:
    return DataSourceApiKeyAuthCredentials(auth_type, api_key, {})


class TestJinaAuth:
    def test_should_initialize_with_valid_bearer_credentials(self) -> None:
        """Test successful initialization with valid bearer credentials"""
        credentials = _credentials()
        auth = JinaAuth(credentials)
        assert auth.api_key == "test_api_key_123"

    def test_should_raise_error_for_invalid_auth_type(self) -> None:
        """Test that non-bearer auth type raises a credential error."""
        credentials = _credentials(auth_type="basic")
        with pytest.raises(InvalidDataSourceApiKeyAuthCredentialsError) as exc_info:
            JinaAuth(credentials)
        assert str(exc_info.value) == "Invalid auth type, Jina Reader auth type must be Bearer"

    def test_should_raise_error_for_missing_api_key(self) -> None:
        """Test that an empty API key raises a credential error."""
        credentials = _credentials(api_key="")
        with pytest.raises(InvalidDataSourceApiKeyAuthCredentialsError) as exc_info:
            JinaAuth(credentials)
        assert str(exc_info.value) == "No API key provided"

    @patch("services.data_source.auth.jina.jina._http_client.post", autospec=True)
    def test_should_validate_valid_credentials_successfully(self, mock_post: MagicMock) -> None:
        """Test successful credential validation"""
        mock_post.return_value = httpx.Response(200)

        credentials = _credentials()
        auth = JinaAuth(credentials)
        result = auth.validate_credentials()

        assert result is True
        mock_post.assert_called_once_with(
            "https://r.jina.ai",
            headers={"Content-Type": "application/json", "Authorization": "Bearer test_api_key_123"},
            json={"url": "https://example.com"},
        )

    @patch("services.data_source.auth.jina.jina._http_client.post", autospec=True)
    def test_should_handle_http_402_error(self, mock_post: MagicMock) -> None:
        """Test handling of 402 Payment Required error"""
        mock_post.return_value = httpx.Response(402, json={"error": "Payment required"})

        credentials = _credentials()
        auth = JinaAuth(credentials)

        with pytest.raises(DataSourceApiKeyAuthCredentialValidationError) as exc_info:
            auth.validate_credentials()
        assert str(exc_info.value) == "Failed to authorize. Status code: 402. Error: Payment required"

    @patch("services.data_source.auth.jina.jina._http_client.post", autospec=True)
    def test_should_handle_http_error_with_non_json_text_response(self, mock_post: MagicMock) -> None:
        """Test handling of known HTTP errors with non-JSON text response."""
        mock_post.return_value = httpx.Response(402, text="Payment required")

        credentials = _credentials()
        auth = JinaAuth(credentials)

        with pytest.raises(DataSourceApiKeyAuthCredentialValidationError) as exc_info:
            auth.validate_credentials()
        assert str(exc_info.value) == "Failed to authorize. Status code: 402. Error: Payment required"

    @pytest.mark.parametrize(
        ("status_code", "body"),
        [(402, '"Payment required"'), (402, "[]"), (401, "null"), (403, '"Forbidden"')],
        ids=["string-402", "array-402", "null-401", "string-403"],
    )
    @patch("services.data_source.auth.jina.jina._http_client.post", autospec=True)
    def test_should_handle_json_error_body_that_is_not_an_object(
        self, mock_post: MagicMock, status_code: int, body: str
    ) -> None:
        """A JSON string, array or null body is reported like a non-JSON body."""
        mock_post.return_value = httpx.Response(status_code, text=body)

        auth = JinaAuth(_credentials())

        with pytest.raises(DataSourceApiKeyAuthCredentialValidationError) as exc_info:
            auth.validate_credentials()
        assert str(exc_info.value) == f"Failed to authorize. Status code: {status_code}. Error: {body}"

    @patch("services.data_source.auth.jina.jina._http_client.post", autospec=True)
    def test_should_handle_http_409_error(self, mock_post: MagicMock) -> None:
        """Test handling of 409 Conflict error"""
        mock_post.return_value = httpx.Response(409, json={"error": "Conflict error"})

        credentials = _credentials()
        auth = JinaAuth(credentials)

        with pytest.raises(DataSourceApiKeyAuthCredentialValidationError) as exc_info:
            auth.validate_credentials()
        assert str(exc_info.value) == "Failed to authorize. Status code: 409. Error: Conflict error"

    @pytest.mark.parametrize("status_code", [402, 409, 403])
    @pytest.mark.parametrize("response_text", ['["Forbidden"]', "[]", "null", '"Forbidden"', "123", "false"])
    @patch("services.data_source.auth.jina.jina._http_client.post", autospec=True)
    def test_should_handle_non_object_json_error_response(
        self, mock_post: MagicMock, status_code: int, response_text: str
    ) -> None:
        mock_post.return_value = httpx.Response(status_code, text=response_text)

        with pytest.raises(DataSourceApiKeyAuthCredentialValidationError) as exc_info:
            JinaAuth(_credentials()).validate_credentials()

        assert str(exc_info.value) == f"Failed to authorize. Status code: {status_code}. Error: {response_text}"

    @pytest.mark.parametrize("status_code", [402, 409, 403])
    @pytest.mark.parametrize(
        ("response_text", "expected_error"),
        [
            ('{"error":"Forbidden","extra":"ignored"}', "Forbidden"),
            ('{"message":"Denied"}', "Unknown error occurred"),
            ('{"error":""}', ""),
            ('{"error":null}', "None"),
            ('{"error":{"message":"Denied"}}', "{'message': 'Denied'}"),
            ('{"error":["Denied"]}', "['Denied']"),
        ],
    )
    @patch("services.data_source.auth.jina.jina._http_client.post", autospec=True)
    def test_should_preserve_json_object_error_values(
        self, mock_post: MagicMock, status_code: int, response_text: str, expected_error: str
    ) -> None:
        mock_post.return_value = httpx.Response(status_code, text=response_text)

        with pytest.raises(DataSourceApiKeyAuthCredentialValidationError) as exc_info:
            JinaAuth(_credentials()).validate_credentials()

        assert str(exc_info.value) == f"Failed to authorize. Status code: {status_code}. Error: {expected_error}"

    @pytest.mark.parametrize("status_code", [402, 409, 403])
    @pytest.mark.parametrize("response_text", ["Forbidden", '{"error":'])
    @patch("services.data_source.auth.jina.jina._http_client.post", autospec=True)
    def test_should_preserve_unparseable_error_response_text(
        self, mock_post: MagicMock, status_code: int, response_text: str
    ) -> None:
        mock_post.return_value = httpx.Response(status_code, text=response_text)

        with pytest.raises(DataSourceApiKeyAuthCredentialValidationError) as exc_info:
            JinaAuth(_credentials()).validate_credentials()

        assert str(exc_info.value) == f"Failed to authorize. Status code: {status_code}. Error: {response_text}"

    @pytest.mark.parametrize("status_code", [402, 409])
    @patch("services.data_source.auth.jina.jina._http_client.post", autospec=True)
    def test_should_preserve_empty_known_error_response(self, mock_post: MagicMock, status_code: int) -> None:
        mock_post.return_value = httpx.Response(status_code)

        with pytest.raises(DataSourceApiKeyAuthCredentialValidationError) as exc_info:
            JinaAuth(_credentials()).validate_credentials()

        assert str(exc_info.value) == f"Failed to authorize. Status code: {status_code}. Error: Unknown error occurred"

    @pytest.mark.parametrize("status_code", [429, 500, 502, 503])
    @pytest.mark.parametrize("response_text", ["", "null"])
    @patch("services.data_source.auth.jina.jina._http_client.post", autospec=True)
    def test_should_map_upstream_failure_to_provider_unavailable(
        self,
        mock_post: MagicMock,
        status_code: int,
        response_text: str,
    ) -> None:
        mock_post.return_value = httpx.Response(status_code, text=response_text)

        auth = JinaAuth(_credentials())

        with pytest.raises(DataSourceApiKeyAuthProviderUnavailableError) as exc_info:
            auth.validate_credentials()

        assert exc_info.value.provider == "jinareader"
        assert exc_info.value.status_code == status_code

    @patch("services.data_source.auth.jina.jina._http_client.post", autospec=True)
    def test_should_handle_unexpected_error_with_text_response(self, mock_post: MagicMock) -> None:
        """Test handling of unexpected errors with text response"""
        mock_post.return_value = httpx.Response(403, json={"error": "Forbidden"})

        credentials = _credentials()
        auth = JinaAuth(credentials)

        with pytest.raises(DataSourceApiKeyAuthCredentialValidationError) as exc_info:
            auth.validate_credentials()
        assert str(exc_info.value) == "Failed to authorize. Status code: 403. Error: Forbidden"

    @patch("services.data_source.auth.jina.jina._http_client.post", autospec=True)
    def test_should_handle_unexpected_error_with_non_json_text_response(self, mock_post: MagicMock) -> None:
        """Test handling of unexpected errors with non-JSON text response."""
        mock_post.return_value = httpx.Response(403, text="Forbidden")

        credentials = _credentials()
        auth = JinaAuth(credentials)

        with pytest.raises(DataSourceApiKeyAuthCredentialValidationError) as exc_info:
            auth.validate_credentials()
        assert str(exc_info.value) == "Failed to authorize. Status code: 403. Error: Forbidden"

    @patch("services.data_source.auth.jina.jina._http_client.post", autospec=True)
    def test_should_handle_unexpected_error_without_text(self, mock_post: MagicMock) -> None:
        """Test handling of unexpected errors without text response"""
        mock_post.return_value = httpx.Response(404)

        credentials = _credentials()
        auth = JinaAuth(credentials)

        with pytest.raises(DataSourceApiKeyAuthCredentialValidationError) as exc_info:
            auth.validate_credentials()
        assert str(exc_info.value) == "Unexpected error occurred while trying to authorize. Status code: 404"

    @patch("services.data_source.auth.jina.jina._http_client.post", autospec=True)
    def test_should_handle_network_errors(self, mock_post: MagicMock) -> None:
        """Test handling of network connection errors"""
        mock_post.side_effect = httpx.ConnectError("Network error")

        credentials = _credentials()
        auth = JinaAuth(credentials)

        with pytest.raises(httpx.ConnectError):
            auth.validate_credentials()

    def test_should_not_expose_api_key_in_error_messages(self) -> None:
        """Test that API key is not exposed in error messages"""
        credentials = _credentials(api_key="super_secret_key_12345")
        auth = JinaAuth(credentials)

        # Verify API key is stored but not in any error message
        assert auth.api_key == "super_secret_key_12345"

        # Test various error scenarios don't expose the key
        with pytest.raises(InvalidDataSourceApiKeyAuthCredentialsError) as exc_info:
            JinaAuth(_credentials(auth_type="basic", api_key="super_secret_key_12345"))
        assert "super_secret_key_12345" not in str(exc_info.value)
