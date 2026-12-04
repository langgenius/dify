"""Private temporary skill capability, exact native binding and immutable selector."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from flask import Flask

from controllers.inner_api import bp
from controllers.inner_api.agent import temporary_skills as module
from services.agent.config_service import ConfigDownloadRequest
from services.agent_calls.contracts import CallStatus, InvalidCallStateError, TargetKind
from tests.helpers.unit.config_override import config_overrides_context


@pytest.fixture
def route(monkeypatch):
    call, token, run, archive = [str(uuid4()) for _ in range(4)]
    scope = SimpleNamespace(tenant_id="captured-tenant")
    work = SimpleNamespace(scope=scope, status=CallStatus.RUNNING, dispatch_token=token)
    attempt = SimpleNamespace(
        execution_ref=run,
        permit=SimpleNamespace(target=SimpleNamespace(kind=TargetKind.TEMPORARY), snapshot_id="original-parent-run"),
        temporary_configuration=SimpleNamespace(data={"captured": True}),
    )
    page = SimpleNamespace(closed=False)
    downloaded = []

    def download(**kwargs):
        downloaded.append(kwargs)
        return ConfigDownloadRequest("research.zip", "application/zip", 42, "/files/tools/fixed.zip?sign=fixed")

    services = SimpleNamespace(
        native_call_work=SimpleNamespace(get_native_work=lambda value: work if value == call else None),
        agent_calls=SimpleNamespace(
            get_dispatch=lambda *_args: attempt, read_supplements=lambda *_args, **_kwargs: page
        ),
        agent_apps=SimpleNamespace(config_assets=SimpleNamespace(request_captured_skill_download=download)),
    )
    monkeypatch.setattr(module, "application_services", lambda: services)

    def plan(capture, *, secret, tenant_id, source_run_id):
        assert capture.data == {"captured": True}
        assert secret == b"temporary-test-seal"
        assert tenant_id == "captured-tenant"
        assert source_run_id == "original-parent-run"
        return SimpleNamespace(skills=[SimpleNamespace(name="research", archive_id=archive)])

    monkeypatch.setattr(module, "open_temporary_configuration", plan)
    app = Flask(__name__)
    app.config.update(TESTING=True, RESTX_ERROR_404_HELP=False)
    app.register_blueprint(bp)
    with config_overrides_context(
        PLUGIN_DAEMON_KEY="enabled", INNER_API_KEY_FOR_PLUGIN="temporary-key", SECRET_KEY="temporary-test-seal"
    ):
        yield SimpleNamespace(
            client=app.test_client(),
            work=work,
            attempt=attempt,
            page=page,
            services=services,
            downloaded=downloaded,
            archive=archive,
            body={"call_id": call, "dispatch_token": token, "run_id": run, "name": "research"},
        )


def post(route, **updates):
    return route.client.post(
        "/inner/api/agent-call/temporary-skill-download",
        headers={"X-Inner-Api-Key": "temporary-key"},
        json=route.body | updates,
    )


def test_exact_captured_skill_downloads_without_parent_config_authority(route):
    result = post(route)
    assert result.status_code == 200
    assert result.get_json()["download_uri"] == "/files/tools/fixed.zip?sign=fixed"
    assert route.downloaded == [{"tenant_id": "captured-tenant", "archive_id": route.archive, "name": "research"}]


@pytest.mark.parametrize("field", ["call_id", "dispatch_token", "run_id"])
def test_wrong_attempt_identity_is_opaque(route, field):
    assert post(route, **{field: str(uuid4())}).status_code == 404
    assert not route.downloaded


@pytest.mark.parametrize(
    "changes", [{"name": "uncaptured"}, {"name": "../private"}, {"archive_id": str(uuid4())}, {"tenant_id": "foreign"}]
)
def test_arbitrary_archive_name_or_scope_cannot_be_selected(route, changes):
    assert post(route, **changes).status_code in {400, 404}
    assert not route.downloaded


@pytest.mark.parametrize("reason", ["finished", "closed", "native", "stale"])
def test_inactive_or_non_temporary_attempt_cannot_sign(route, reason):
    if reason == "finished":
        route.work.status = CallStatus.SUCCEEDED
    elif reason == "closed":
        route.page.closed = True
    elif reason == "native":
        route.attempt.permit.target.kind = TargetKind.DIFY
    else:

        def stale(*_args):
            raise InvalidCallStateError("stale")

        route.services.agent_calls.get_dispatch = stale
    assert post(route).status_code == 404
    assert not route.downloaded


def test_inner_auth_is_required(route):
    response = route.client.post("/inner/api/agent-call/temporary-skill-download", json=route.body)
    assert response.status_code == 404  # Existing inner transport deliberately hides invalid credentials.
    assert not route.downloaded


def test_invalid_tenant_or_source_seal_is_opaque(route, monkeypatch):
    def invalid_capture(*_args, **_kwargs):
        raise ValueError("invalid sealed capture")

    monkeypatch.setattr(module, "open_temporary_configuration", invalid_capture)
    assert post(route).status_code == 404
    assert not route.downloaded
