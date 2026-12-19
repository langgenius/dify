"""Real inner credential routes composed with test-local persistence."""

from collections.abc import Callable

import pytest
from flask import Flask
from flask.testing import FlaskClient

from controllers.inner_api import bp
from extensions.ext_application_services import ApplicationServices


@pytest.fixture
def credential_client(
    application_service_graph: ApplicationServices,
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> FlaskClient:
    """Mount the credential routes with distinct plugin and Enterprise keys after setup."""
    config_overrides(
        INNER_API=True,
        INNER_API_KEY="enterprise-key",
        PLUGIN_DAEMON_KEY="daemon",
        INNER_API_KEY_FOR_PLUGIN="plugin-key",
    )
    monkeypatch.setattr("controllers.console.wraps._is_setup_completed", lambda: True)
    app = Flask(__name__)
    app.config.update(TESTING=True, RESTX_ERROR_404_HELP=False)
    app.extensions["application_services"] = application_service_graph
    app.register_blueprint(bp)
    return app.test_client()
