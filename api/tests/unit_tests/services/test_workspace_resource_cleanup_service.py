from inspect import unwrap
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from controllers.inner_api.workspace.workspace import EnterpriseWorkspaceResourceDeletion
from services import workspace_resource_cleanup_service as cleanup


@pytest.mark.parametrize("broker_failure", [True, False])
def test_workspace_cleanup_schedules_empty_dataset_before_removing_it(monkeypatch, broker_failure):
    workspace_id = uuid4()
    dataset = MagicMock(id=str(uuid4()), doc_form=None)
    session = MagicMock()
    session.scalars.return_value.all.side_effect = [[], [dataset]]
    monkeypatch.setattr(cleanup.db, "session", session)
    publish = MagicMock(side_effect=RuntimeError("broker unavailable") if broker_failure else None)
    monkeypatch.setattr(cleanup.clean_dataset_task, "delay", publish)
    delete = unwrap(EnterpriseWorkspaceResourceDeletion.delete)
    if broker_failure:
        with pytest.raises(RuntimeError, match="broker unavailable"):
            delete(EnterpriseWorkspaceResourceDeletion(), workspace_id)
        session.delete.assert_not_called()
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
        dataset.collection_binding_id,
        "text_model",
        dataset.pipeline_id,
    )
    for call in session.scalars.call_args_list:
        assert str(workspace_id) in call.args[0].compile().params.values()


def test_resource_cleanup_requires_workspace_inner_api_key(monkeypatch):
    from flask import Flask
    from werkzeug.exceptions import Unauthorized

    from configs import dify_config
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
