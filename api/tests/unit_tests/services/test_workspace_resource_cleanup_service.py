from collections.abc import Iterator
from inspect import unwrap
from unittest.mock import MagicMock, Mock, call
from uuid import uuid4

import pytest
from flask import Flask
from sqlalchemy import create_engine, delete, event, select, update
from sqlalchemy.orm import Session

from configs import dify_config
from controllers.inner_api import bp
from controllers.inner_api.workspace.workspace import EnterpriseWorkspaceResourceDeletion
from models import App, Dataset
from models.model import AppMode
from services import app_service
from services import workspace_resource_cleanup_service as cleanup
from services.errors.enterprise import EnterpriseAPIError


@pytest.fixture
def session(monkeypatch: pytest.MonkeyPatch) -> Iterator[Session]:
    engine = create_engine("sqlite://")
    try:
        for model in (App, Dataset):
            model.__table__.create(engine)
        with Session(engine, expire_on_commit=True) as session:
            monkeypatch.setattr(cleanup.db, "session", session)
            yield session
    finally:
        engine.dispose()


@pytest.fixture
def effects(monkeypatch: pytest.MonkeyPatch) -> Mock:
    effects = Mock()
    features = Mock()
    features.return_value.webapp_auth.enabled = True
    monkeypatch.setattr(app_service.FeatureService, "get_system_features", features)
    monkeypatch.setattr(app_service.dify_config, "BILLING_ENABLED", True)
    monkeypatch.setattr(app_service.app_was_deleted, "send", effects.signal)
    monkeypatch.setattr(app_service.EnterpriseService.WebAppAuth, "cleanup_webapp", effects.acl)
    monkeypatch.setattr(app_service.BillingService, "clean_billing_info_cache", effects.billing)
    monkeypatch.setattr(app_service.remove_app_and_related_data_task, "delay", effects.app)
    monkeypatch.setattr(cleanup.clean_dataset_task, "delay", effects.dataset)
    return effects


def _app(tenant_id: str) -> App:
    return App(id=str(uuid4()), tenant_id=tenant_id, name="chat", mode=AppMode.CHAT, enable_site=True, enable_api=True)


def _dataset(tenant_id: str) -> Dataset:
    return Dataset(
        id=str(uuid4()), tenant_id=tenant_id, name="empty", created_by=str(uuid4()), chunk_structure="text_model"
    )


@pytest.mark.parametrize("workspace_cleanup", [True, False])
def test_app_deletion_order(monkeypatch: pytest.MonkeyPatch, effects: Mock, workspace_cleanup: bool) -> None:
    app = _app(str(uuid4()))
    monkeypatch.setattr(cleanup.db, "session", effects.session)
    app_service.AppService().delete_app(app, workspace_cleanup=workspace_cleanup)

    publish = call.app(tenant_id=app.tenant_id, app_id=app.id)
    deletion = [call.session.delete(app), call.session.commit(), call.acl(app.id), call.billing(app.tenant_id)]
    expected = [publish, *deletion] if workspace_cleanup else [*deletion, publish]
    assert effects.mock_calls == [call.signal(app), *expected]


@pytest.mark.parametrize("failure", ["publish", "flush"])
def test_failed_app_deletion_preserves_access_settings(session: Session, effects: Mock, failure: str) -> None:
    tenant_id = str(uuid4())
    app = _app(tenant_id)
    app_id = app.id
    session.add_all([app, _dataset(tenant_id)])
    session.commit()
    if failure == "publish":
        effects.app.side_effect = RuntimeError("broker unavailable")
    else:
        # Fail after SQLite has executed DELETE. The session requires an explicit rollback.
        def fail_flush(_session: Session, _context: object) -> None:
            raise RuntimeError("flush failed")

        event.listen(session, "after_flush", fail_flush, once=True)

    with pytest.raises(RuntimeError, match=app_id):
        cleanup.cleanup_workspace_resources(tenant_id)

    effects.app.assert_called_once_with(tenant_id=tenant_id, app_id=app_id)
    effects.acl.assert_not_called()
    effects.billing.assert_not_called()
    assert session.get(App, app_id) is not None
    effects.dataset.assert_called_once()
    assert session.scalar(select(Dataset.id)) is None


def test_enterprise_error_returns_retryable_status(
    session: Session, effects: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant_id = str(uuid4())
    session.add_all([_app(tenant_id), _dataset(tenant_id)])
    session.commit()
    effects.acl.side_effect = EnterpriseAPIError("service unavailable")
    monkeypatch.setattr(dify_config, "EDITION", "CLOUD")
    monkeypatch.setattr(dify_config, "INNER_API", True)
    monkeypatch.setattr(dify_config, "INNER_API_KEY", "expected-key")
    app = Flask(__name__)
    app.register_blueprint(bp)

    response = app.test_client().delete(
        f"/inner/api/enterprise/workspace/{tenant_id}/resources", headers={"X-Inner-Api-Key": "expected-key"}
    )

    assert response.status_code == 500
    effects.acl.assert_called_once()
    effects.dataset.assert_called_once()


def test_cleanup_continues_after_errors_and_retries_remaining_resources(session: Session, effects: Mock) -> None:
    tenant_id, other_id = str(uuid4()), str(uuid4())
    apps = [_app(tenant_id), _app(tenant_id)]
    datasets = [_dataset(tenant_id), _dataset(tenant_id)]
    other_app, other_dataset = _app(other_id), _dataset(other_id)
    session.add_all([*apps, *datasets, other_app, other_dataset])
    session.commit()
    effects.app.side_effect = [RuntimeError("broker unavailable"), None]
    effects.dataset.side_effect = [RuntimeError("broker unavailable"), None]

    with pytest.raises(RuntimeError) as error:
        cleanup.cleanup_workspace_resources(tenant_id)

    assert effects.app.call_count == effects.dataset.call_count == 2
    failed_app_id = effects.app.call_args_list[0].kwargs["app_id"]
    failed_dataset_id = effects.dataset.call_args_list[0].args[0]
    assert failed_app_id in str(error.value)
    assert failed_dataset_id in str(error.value)
    assert set(session.scalars(select(App.id))) == {failed_app_id, other_app.id}
    assert set(session.scalars(select(Dataset.id))) == {failed_dataset_id, other_dataset.id}

    effects.reset_mock(side_effect=True)
    cleanup.cleanup_workspace_resources(tenant_id)
    effects.app.assert_called_once_with(tenant_id=tenant_id, app_id=failed_app_id)
    effects.dataset.assert_called_once_with(failed_dataset_id, tenant_id, None, None, None, "text_model", None)
    assert list(session.scalars(select(App.id))) == [other_app.id]
    assert list(session.scalars(select(Dataset.id))) == [other_dataset.id]


def test_cleanup_rechecks_ownership_and_skips_already_removed_rows(session: Session, effects: Mock) -> None:
    tenant_id, other_id = str(uuid4()), str(uuid4())
    session.add_all([_app(tenant_id), _app(tenant_id), _dataset(tenant_id), _dataset(tenant_id)])
    session.commit()

    def move_remaining_app(*, tenant_id: str, app_id: str) -> None:
        session.execute(update(App).where(App.id != app_id).values(tenant_id=other_id))

    def remove_remaining_dataset(dataset_id: str, *_args: object) -> None:
        session.execute(delete(Dataset).where(Dataset.id != dataset_id))

    effects.app.side_effect = move_remaining_app
    effects.dataset.side_effect = remove_remaining_dataset
    cleanup.cleanup_workspace_resources(tenant_id)
    effects.app.assert_called_once()
    effects.dataset.assert_called_once()
    assert list(session.scalars(select(App.tenant_id))) == [other_id]
    assert list(session.scalars(select(Dataset.id))) == []


@pytest.mark.parametrize("broker_failure", [True, False])
def test_workspace_cleanup_schedules_empty_dataset_before_removing_it(
    monkeypatch: pytest.MonkeyPatch, broker_failure: bool
) -> None:
    workspace_id = uuid4()
    dataset = MagicMock(id=str(uuid4()), doc_form=None, collection_binding_id=uuid4(), pipeline_id=uuid4())
    session = MagicMock()
    session.scalars.return_value.all.side_effect = [[], [dataset.id]]
    session.scalar.return_value = dataset
    monkeypatch.setattr(cleanup.db, "session", session)
    publish = MagicMock(side_effect=RuntimeError("broker unavailable") if broker_failure else None)
    monkeypatch.setattr(cleanup.clean_dataset_task, "delay", publish)
    delete = unwrap(EnterpriseWorkspaceResourceDeletion.delete)
    if broker_failure:
        with pytest.raises(RuntimeError, match=dataset.id):
            delete(EnterpriseWorkspaceResourceDeletion(), workspace_id)
        session.delete.assert_not_called()
        session.rollback.assert_called_once_with()
    else:
        _, status = delete(EnterpriseWorkspaceResourceDeletion(), workspace_id)
        assert status == 202
        session.delete.assert_called_once_with(dataset)
        session.commit.assert_called_once()
    publish.assert_called_once_with(
        dataset.id,
        str(workspace_id),
        dataset.indexing_technique,
        dataset.index_struct,
        str(dataset.collection_binding_id),
        "text_model",
        str(dataset.pipeline_id),
    )
    for query in session.scalars.call_args_list:
        assert str(workspace_id) in query.args[0].compile().params.values()
    assert set(session.scalar.call_args.args[0].compile().params.values()) == {str(workspace_id), dataset.id}


def test_resource_cleanup_requires_workspace_inner_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    from werkzeug.exceptions import Unauthorized

    from controllers.inner_api.workspace import workspace as controller

    monkeypatch.setattr(dify_config, "INNER_API", True)
    monkeypatch.setattr(dify_config, "INNER_API_KEY", "expected-key")
    cleanup_call = MagicMock()
    monkeypatch.setattr(controller, "cleanup_workspace_resources", cleanup_call)
    with Flask(__name__).test_request_context(method="DELETE"):
        # Skip setup_required to exercise the actual inner API auth wrapper.
        with pytest.raises(Unauthorized):
            EnterpriseWorkspaceResourceDeletion.delete.__wrapped__(EnterpriseWorkspaceResourceDeletion(), uuid4())
    cleanup_call.assert_not_called()
