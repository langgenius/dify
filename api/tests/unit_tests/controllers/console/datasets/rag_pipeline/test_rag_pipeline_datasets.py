"""Unit tests for rag_pipeline_datasets controller endpoints."""

from __future__ import annotations

from dataclasses import dataclass, field
from inspect import unwrap
from unittest.mock import patch

import pytest
from flask import Flask
from werkzeug.exceptions import Forbidden

from controllers.console.datasets.rag_pipeline import rag_pipeline_datasets as module
from controllers.console.datasets.rag_pipeline.rag_pipeline_datasets import (
    CreateEmptyRagPipelineDatasetApi,
    CreateRagPipelineDatasetApi,
    RagPipelineDatasetImportPayload,
)
from machinery.context import RequestContext
from models.account import Account, TenantAccountRole
from services.rag_pipeline.dsl.contracts import (
    CreateDatasetFromDslCommand,
    ImportCompleted,
    ImportFailed,
    ImportStatus,
    PipelineIcon,
    PipelineImportResult,
)
from services.rbac import contracts as rbac_contracts
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.model_factories import make_account

COMPLETED = ImportCompleted(
    import_id="import-1",
    status=ImportStatus.COMPLETED,
    pipeline_id="pipeline-1",
    dataset_id="ds-1",
    dataset_created=True,
    imported_dsl_version="0.1.0",
)
DEFAULT_ICON = PipelineIcon(icon="📙", icon_type="emoji", icon_background="#FFF4ED", icon_url=None)


@dataclass
class RecordingImports:
    result: PipelineImportResult = COMPLETED
    calls: list[tuple[RequestContext, CreateDatasetFromDslCommand]] = field(default_factory=list)

    def create_dataset_from_dsl(
        self, context: RequestContext, command: CreateDatasetFromDslCommand
    ) -> PipelineImportResult:
        self.calls.append((context, command))
        return self.result


@dataclass(frozen=True)
class _PipelineDslServices:
    importing: RecordingImports


@dataclass(frozen=True)
class _ApplicationServices:
    pipeline_dsl: _PipelineDslServices


@pytest.fixture
def imports(monkeypatch: pytest.MonkeyPatch) -> RecordingImports:
    imports = RecordingImports()
    services = _ApplicationServices(pipeline_dsl=_PipelineDslServices(importing=imports))
    monkeypatch.setattr(module, "application_services", lambda: services)
    return imports


def _account(*, editor: bool) -> Account:
    return make_account(
        account_id=None,
        name="RAG Pipeline Tester",
        email="rag-pipeline@example.com",
        role=TenantAccountRole.EDITOR if editor else TenantAccountRole.NORMAL,
    )


def _payload(**extra: object) -> RagPipelineDatasetImportPayload:
    return RagPipelineDatasetImportPayload.model_validate({"yaml_content": "name: test", **extra})


class TestCreateRagPipelineDatasetApi:
    @pytest.mark.parametrize(
        ("icon_info", "expected_icon"),
        [
            ({}, DEFAULT_ICON),
            (
                {"icon_info": {"icon": "📊", "icon_background": "#CAFFDA", "icon_type": "emoji"}},
                PipelineIcon(icon="📊", icon_type="emoji", icon_background="#CAFFDA", icon_url=None),
            ),
        ],
        ids=["default-icon", "template-icon"],
    )
    def test_post_creates_the_dataset_from_the_dsl(
        self, app: Flask, imports: RecordingImports, icon_info: dict[str, object], expected_icon: PipelineIcon
    ) -> None:
        api = CreateRagPipelineDatasetApi()
        user = _account(editor=True)

        with app.test_request_context("/"):
            response, status = unwrap(api.post)(api, _payload(**icon_info), "tenant-1", user)

        [(context, command)] = imports.calls
        assert (context.account_id, context.active_workspace_id) == (user.id, "tenant-1")
        assert command == CreateDatasetFromDslCommand(yaml_content="name: test", icon=expected_icon)
        assert status == 201
        assert response == {
            "id": "import-1",
            "status": "completed",
            "dataset_id": "ds-1",
            "pipeline_id": "pipeline-1",
            "current_dsl_version": "0.1.0",
            "imported_dsl_version": "0.1.0",
            "error": "",
        }

    def test_post_binds_the_creator_to_the_new_dataset_under_rbac(self, app: Flask, imports: RecordingImports) -> None:
        """RBAC: RAG-pipeline dataset create must keep the creator bound to their own dataset.

        Regression guard for the #42430 flip to automatic_include_workspace_members=False:
        this path bypasses DatasetService.create_empty_dataset (which syncs the creator
        internally), so the controller has to sync the creator explicitly or the creator
        gets 403 on their own dataset.
        """
        api = CreateRagPipelineDatasetApi()
        user = _account(editor=True)
        events: list[str] = []

        with (
            app.test_request_context("/"),
            config_overrides_context(RBAC_ENABLED=True),
            patch.object(
                module.enterprise_rbac_service.RBACService.DatasetAccess,
                "replace_whitelist",
                side_effect=lambda *_args: events.append("replace_whitelist"),
            ) as replace_whitelist,
            patch.object(
                module.enterprise_rbac_service,
                "try_sync_creator_access_policy_member_bindings",
                side_effect=lambda *_args: events.append("sync_creator"),
            ) as sync_creator,
        ):
            response, status = unwrap(api.post)(api, _payload(), "tenant-1", user)

        assert status == 201
        assert response["dataset_id"] == "ds-1"
        replace_whitelist.assert_called_once_with(
            "tenant-1", user.id, "ds-1", rbac_contracts.ReplaceMemberBindings(automatic_include_workspace_members=False)
        )
        sync_creator.assert_called_once_with("tenant-1", user.id, rbac_contracts.RBACResourceType.DATASET, "ds-1")
        # The import is saved before either RBAC call, which run outside the import's transaction.
        assert len(imports.calls) == 1
        assert events == ["replace_whitelist", "sync_creator"]

    def test_post_binds_nobody_when_the_import_fails(self, app: Flask, imports: RecordingImports) -> None:
        imports.result = ImportFailed(import_id="import-1", error="Invalid YAML format: boom")
        api = CreateRagPipelineDatasetApi()

        with (
            app.test_request_context("/"),
            config_overrides_context(RBAC_ENABLED=True),
            patch.object(module.enterprise_rbac_service.RBACService.DatasetAccess, "replace_whitelist") as replace,
        ):
            response, status = unwrap(api.post)(api, _payload(), "tenant-1", _account(editor=True))

        assert (status, response["status"], response["error"]) == (201, "failed", "Invalid YAML format: boom")
        replace.assert_not_called()

    def test_post_forbidden_non_editor(self, app: Flask, imports: RecordingImports) -> None:
        api = CreateRagPipelineDatasetApi()

        with app.test_request_context("/"), pytest.raises(Forbidden):
            unwrap(api.post)(api, _payload(), "tenant-1", _account(editor=False))

        assert imports.calls == []

    def test_payload_requires_yaml_content(self) -> None:
        with pytest.raises(ValueError, match="1 validation error for RagPipelineDatasetImportPayload\\\nyaml_content"):
            RagPipelineDatasetImportPayload.model_validate({})


class TestCreateEmptyRagPipelineDatasetApi:
    def test_post_forbidden_non_editor(self, app: Flask) -> None:
        api = CreateEmptyRagPipelineDatasetApi()
        method = unwrap(api.post)

        user = _account(editor=False)

        with app.test_request_context("/"):
            with pytest.raises(Forbidden):
                method(api, "tenant-1", user)
