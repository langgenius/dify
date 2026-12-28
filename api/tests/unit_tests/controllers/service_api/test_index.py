"""
Unit tests for Service API Index endpoint
"""

from unittest.mock import patch

import pytest
from flask import Flask

from controllers.service_api import bp as service_api_bp
from controllers.service_api import index as index_module


@pytest.fixture(scope="module")
def service_api_index_app() -> Flask:
    app = Flask(__name__)
    app.config["TESTING"] = True
    app.register_blueprint(service_api_bp)
    return app


class TestIndexApi:
    """Test suite for IndexApi resource."""

    def test_root_route_returns_public_api_info(self, service_api_index_app: Flask) -> None:
        """Exercise the registered blueprint so Flask-RESTX cannot shadow the resource."""
        with patch.object(index_module.dify_config.project, "version", "1.0.0-route-test"):
            response = service_api_index_app.test_client().get("/v1/")

        assert response.status_code == 200
        assert response.get_json() == {
            "welcome": "Dify OpenAPI",
            "api_version": "v1",
            "server_version": "1.0.0-route-test",
        }
        root_rules = [rule for rule in service_api_index_app.url_map.iter_rules() if rule.rule == "/v1/"]
        assert [rule.endpoint for rule in root_rules] == ["service_api.root"]

    def test_datasource_credentials_route_is_not_registered(self, service_api_index_app: Flask) -> None:
        assert not any(rule.rule == "/v1/datasource-credentials" for rule in service_api_index_app.url_map.iter_rules())
        assert service_api_index_app.test_client().get("/v1/datasource-credentials").status_code == 404
