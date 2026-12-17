from collections.abc import Callable, Iterator, Mapping
from unittest.mock import patch

import httpx
import pytest
from pytest_mock import MockerFixture

from core.plugin.impl.endpoint import PluginEndpointClient
from core.plugin.impl.exc import PluginDaemonInternalServerError


class TestEndpointClientImplCases:
    class TestPluginEndpointClientImpl:
        @pytest.mark.parametrize(
            "mutate",
            [
                pytest.param(
                    lambda client: client.create_endpoint("tenant-1", "user-1", "org/plugin:1", "endpoint-a", {}),
                    id="create",
                ),
                pytest.param(
                    lambda client: client.update_endpoint("tenant-1", "user-1", "endpoint-1", "renamed", {}),
                    id="update",
                ),
                pytest.param(lambda client: client.delete_endpoint("tenant-1", "user-1", "endpoint-1"), id="delete"),
                pytest.param(lambda client: client.enable_endpoint("tenant-1", "user-1", "endpoint-1"), id="enable"),
                pytest.param(lambda client: client.disable_endpoint("tenant-1", "user-1", "endpoint-1"), id="disable"),
            ],
        )
        def test_mutation_rejects_false_daemon_result(
            self, mocker: MockerFixture, mutate: Callable[[PluginEndpointClient], bool]
        ) -> None:
            client = PluginEndpointClient()
            mocker.patch.object(
                client,
                "_request",
                return_value=httpx.Response(
                    200,
                    request=httpx.Request("POST", "https://daemon.test/endpoint"),
                    json={"code": 0, "message": "success", "data": False},
                ),
            )

            with pytest.raises(PluginDaemonInternalServerError, match="Plugin daemon failed to"):
                mutate(client)

        def test_create_endpoint(self, mocker: MockerFixture) -> None:
            client = PluginEndpointClient()
            request_mock = mocker.patch.object(client, "_request_with_plugin_daemon_response", return_value=True)

            result = client.create_endpoint("tenant-1", "user-1", "org/plugin:1", "endpoint-a", {"k": "v"})

            assert result
            assert request_mock.call_count == 1
            args = request_mock.call_args.args
            kwargs = request_mock.call_args.kwargs
            assert args[:3] == ("POST", "plugin/tenant-1/endpoint/setup", bool)
            assert kwargs["data"]["plugin_unique_identifier"] == "org/plugin:1"

        def test_list_endpoints(self, mocker: MockerFixture) -> None:
            client = PluginEndpointClient()
            request_mock = mocker.patch.object(
                client, "_request_with_plugin_daemon_response", return_value=["endpoint"]
            )

            result = client.list_endpoints("tenant-1", "user-1", 2, 20)

            assert result == ["endpoint"]
            assert request_mock.call_args.args[1] == "plugin/tenant-1/endpoint/list"
            assert request_mock.call_args.kwargs["params"] == {"page": 2, "page_size": 20}

        def test_list_endpoints_for_single_plugin(self, mocker: MockerFixture) -> None:
            client = PluginEndpointClient()
            request_mock = mocker.patch.object(
                client, "_request_with_plugin_daemon_response", return_value=["endpoint"]
            )

            result = client.list_endpoints_for_single_plugin("tenant-1", "user-1", "org/plugin", 1, 10)

            assert result == ["endpoint"]
            assert request_mock.call_args.args[1] == "plugin/tenant-1/endpoint/list/plugin"
            assert request_mock.call_args.kwargs["params"] == {
                "plugin_id": "org/plugin",
                "page": 1,
                "page_size": 10,
            }

        def test_update_endpoint(self, mocker: MockerFixture) -> None:
            client = PluginEndpointClient()
            request_mock = mocker.patch.object(client, "_request_with_plugin_daemon_response", return_value=True)

            result = client.update_endpoint("tenant-1", "user-1", "endpoint-1", "renamed", {"x": 1})

            assert result
            assert request_mock.call_args.args[:3] == ("POST", "plugin/tenant-1/endpoint/update", bool)

        def test_enable_and_disable_endpoint(self, mocker: MockerFixture) -> None:
            client = PluginEndpointClient()
            request_mock = mocker.patch.object(client, "_request_with_plugin_daemon_response", return_value=True)

            assert client.enable_endpoint("tenant-1", "user-1", "endpoint-1")
            assert client.disable_endpoint("tenant-1", "user-1", "endpoint-1")

            calls = request_mock.call_args_list
            assert calls[0].args[1] == "plugin/tenant-1/endpoint/enable"
            assert calls[1].args[1] == "plugin/tenant-1/endpoint/disable"

        def test_delete_endpoint_idempotent_and_re_raise(self, mocker: MockerFixture) -> None:
            client = PluginEndpointClient()
            request_mock = mocker.patch.object(client, "_request_with_plugin_daemon_response")

            request_mock.side_effect = PluginDaemonInternalServerError("record not found")
            assert client.delete_endpoint("tenant-1", "user-1", "endpoint-1")

            request_mock.side_effect = PluginDaemonInternalServerError("permission denied")
            with pytest.raises(PluginDaemonInternalServerError) as exc_info:
                client.delete_endpoint("tenant-1", "user-1", "endpoint-1")
            assert "permission denied" in exc_info.value.description


"""Unit tests for PluginEndpointClient functionality.

This test module covers the endpoint client operations including:
- Successful endpoint deletion
- Idempotent delete behavior (record not found)
- Non-idempotent delete behavior (other errors)

Tests follow the Arrange-Act-Assert pattern for clarity.
"""


class TestEndpointClientCases:
    @staticmethod
    @pytest.fixture(autouse=True)
    def _patch_shared_httpx_client() -> Iterator[None]:
        """Patch module-level client methods to delegate to module httpx.request/stream."""

        def request(
            *,
            method: str,
            url: str,
            headers: Mapping[str, str] | None = None,
            params: Mapping[str, str | int] | None = None,
            files: None = None,
            timeout: httpx.Timeout | None = None,
            data: Mapping[str, object] | None = None,
            content: bytes | str | None = None,
        ) -> httpx.Response:
            response = httpx.request(
                method,
                url,
                headers=headers,
                params=params,
                files=files,
                timeout=timeout,
                data=data,
                content=content,
            )
            response.request = httpx.Request(method, url)
            return response

        with (
            patch("core.plugin.impl.base._httpx_client.request", side_effect=request),
            patch("core.plugin.impl.base._httpx_client.stream", side_effect=lambda **kw: httpx.stream(**kw)),
        ):
            yield

    class TestPluginEndpointClientDelete:
        """Unit tests for PluginEndpointClient delete_endpoint operation.

        Tests cover:
        - Successful endpoint deletion
        - Idempotent behavior when endpoint is already deleted (record not found)
        - Non-idempotent behavior for other errors
        """

        @pytest.fixture
        def endpoint_client(self) -> PluginEndpointClient:
            """Create a PluginEndpointClient instance for testing."""
            return PluginEndpointClient()

        @pytest.fixture
        def mock_config(self, config_overrides: Callable[..., None]) -> None:
            """Mock plugin daemon configuration."""
            config_overrides(PLUGIN_DAEMON_URL="http://127.0.0.1:5002", PLUGIN_DAEMON_KEY="test-api-key")

        def test_delete_endpoint_success(self, endpoint_client: PluginEndpointClient, mock_config: None) -> None:
            """Test successful endpoint deletion.

            Given:
                - A valid tenant_id, user_id, and endpoint_id
                - The plugin daemon returns success response
            When:
                - delete_endpoint is called
            Then:
                - The method should return True
                - The request should be made with correct parameters
            """
            # Arrange
            tenant_id = "tenant-123"
            user_id = "user-456"
            endpoint_id = "endpoint-789"

            mock_response = httpx.Response(
                200,
                json={
                    "code": 0,
                    "message": "success",
                    "data": True,
                },
            )

            with patch("httpx.request", return_value=mock_response, autospec=True):
                # Act
                result = endpoint_client.delete_endpoint(
                    tenant_id=tenant_id,
                    user_id=user_id,
                    endpoint_id=endpoint_id,
                )

                # Assert
                assert result

        def test_delete_endpoint_idempotent_record_not_found(
            self, endpoint_client: PluginEndpointClient, mock_config: None
        ) -> None:
            """Test idempotent delete behavior when endpoint is already deleted.

            Given:
                - A valid tenant_id, user_id, and endpoint_id
                - The plugin daemon returns "record not found" error
            When:
                - delete_endpoint is called
            Then:
                - The method should return True (idempotent behavior)
                - No exception should be raised
            """
            # Arrange
            tenant_id = "tenant-123"
            user_id = "user-456"
            endpoint_id = "endpoint-789"

            mock_response = httpx.Response(
                200,
                json={
                    "code": -1,
                    "message": (
                        '{"error_type": "PluginDaemonInternalServerError", '
                        '"message": "failed to remove endpoint: record not found"}'
                    ),
                },
            )

            with patch("httpx.request", return_value=mock_response, autospec=True):
                # Act
                result = endpoint_client.delete_endpoint(
                    tenant_id=tenant_id,
                    user_id=user_id,
                    endpoint_id=endpoint_id,
                )

                # Assert - should return True instead of raising an error
                assert result

        def test_delete_endpoint_non_idempotent_other_errors(
            self, endpoint_client: PluginEndpointClient, mock_config: None
        ) -> None:
            """Test non-idempotent delete behavior for other errors.

            Given:
                - A valid tenant_id, user_id, and endpoint_id
                - The plugin daemon returns a different error (not "record not found")
            When:
                - delete_endpoint is called
            Then:
                - The method should raise PluginDaemonInternalServerError
            """
            # Arrange
            tenant_id = "tenant-123"
            user_id = "user-456"
            endpoint_id = "endpoint-789"

            mock_response = httpx.Response(
                200,
                json={
                    "code": -1,
                    "message": (
                        '{"error_type": "PluginDaemonInternalServerError", '
                        '"message": "failed to remove endpoint: internal server error"}'
                    ),
                },
            )

            with patch("httpx.request", return_value=mock_response, autospec=True):
                # Act & Assert
                with pytest.raises(PluginDaemonInternalServerError) as exc_info:
                    endpoint_client.delete_endpoint(
                        tenant_id=tenant_id,
                        user_id=user_id,
                        endpoint_id=endpoint_id,
                    )

                # Assert - the error message should not be "record not found"
                assert "record not found" not in exc_info.value.description

        def test_delete_endpoint_idempotent_case_insensitive(
            self, endpoint_client: PluginEndpointClient, mock_config: None
        ) -> None:
            """Test idempotent delete behavior with case-insensitive error message.

            Given:
                - A valid tenant_id, user_id, and endpoint_id
                - The plugin daemon returns "Record Not Found" error (different case)
            When:
                - delete_endpoint is called
            Then:
                - The method should return True (idempotent behavior)
            """
            # Arrange
            tenant_id = "tenant-123"
            user_id = "user-456"
            endpoint_id = "endpoint-789"

            mock_response = httpx.Response(
                200,
                json={
                    "code": -1,
                    "message": '{"error_type": "PluginDaemonInternalServerError", "message": "Record Not Found"}',
                },
            )

            with patch("httpx.request", return_value=mock_response, autospec=True):
                # Act
                result = endpoint_client.delete_endpoint(
                    tenant_id=tenant_id,
                    user_id=user_id,
                    endpoint_id=endpoint_id,
                )

                # Assert - should still return True
                assert result

        def test_delete_endpoint_multiple_calls_idempotent(
            self, endpoint_client: PluginEndpointClient, mock_config: None
        ) -> None:
            """Test that multiple delete calls are idempotent.

            Given:
                - A valid tenant_id, user_id, and endpoint_id
                - The first call succeeds
                - Subsequent calls return "record not found"
            When:
                - delete_endpoint is called multiple times
            Then:
                - All calls should return True
            """
            # Arrange
            tenant_id = "tenant-123"
            user_id = "user-456"
            endpoint_id = "endpoint-789"

            # First call - success
            mock_response_success = httpx.Response(
                200,
                json={
                    "code": 0,
                    "message": "success",
                    "data": True,
                },
            )

            # Second call - record not found
            mock_response_not_found = httpx.Response(
                200,
                json={
                    "code": -1,
                    "message": (
                        '{"error_type": "PluginDaemonInternalServerError", '
                        '"message": "failed to remove endpoint: record not found"}'
                    ),
                },
            )

            with patch("httpx.request", autospec=True) as mock_request:
                # Act - first call
                mock_request.return_value = mock_response_success
                result1 = endpoint_client.delete_endpoint(
                    tenant_id=tenant_id,
                    user_id=user_id,
                    endpoint_id=endpoint_id,
                )

                # Act - second call (already deleted)
                mock_request.return_value = mock_response_not_found
                result2 = endpoint_client.delete_endpoint(
                    tenant_id=tenant_id,
                    user_id=user_id,
                    endpoint_id=endpoint_id,
                )

                # Assert - both should return True
                assert result1
                assert result2

        def test_delete_endpoint_non_idempotent_unauthorized_error(
            self, endpoint_client: PluginEndpointClient, mock_config: None
        ) -> None:
            """Test that authorization errors are not treated as idempotent.

            Given:
                - A valid tenant_id, user_id, and endpoint_id
                - The plugin daemon returns an unauthorized error
            When:
                - delete_endpoint is called
            Then:
                - The method should raise the appropriate error (not return True)
            """
            # Arrange
            tenant_id = "tenant-123"
            user_id = "user-456"
            endpoint_id = "endpoint-789"

            mock_response = httpx.Response(
                200,
                json={
                    "code": -1,
                    "message": '{"error_type": "PluginDaemonUnauthorizedError", "message": "unauthorized access"}',
                },
            )

            with patch("httpx.request", return_value=mock_response, autospec=True):
                # Act & Assert
                with pytest.raises(
                    Exception,
                    match=r"req_id: \S* PluginDaemonUnauthorizedError: unauthorized access",
                ) as exc_info:
                    endpoint_client.delete_endpoint(
                        tenant_id=tenant_id,
                        user_id=user_id,
                        endpoint_id=endpoint_id,
                    )

                # Assert - should not return True for unauthorized errors
                assert exc_info.value.__class__.__name__ == "PluginDaemonUnauthorizedError"
