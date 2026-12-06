from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from inspect import unwrap
from unittest.mock import ANY, PropertyMock, patch

import pytest
from flask import Flask
from sqlalchemy import Engine, Table
from sqlalchemy.orm import Session
from werkzeug.exceptions import Forbidden, NotFound

from controllers.common.errors import InvalidArgumentError
from controllers.console import console_ns
from controllers.console.datasets.rag_pipeline import rag_pipeline as module
from controllers.console.datasets.rag_pipeline.rag_pipeline import (
    CustomizedPipelineTemplateApi,
    CustomizedPipelineTemplatePayload,
    PipelineTemplateDetailApi,
    PipelineTemplateDetailQuery,
    PipelineTemplateListApi,
    PipelineTemplateListQuery,
    PublishCustomizedPipelineTemplateApi,
)
from machinery.context import RequestContext
from models.account import Account, TenantAccountRole
from models.dataset import Dataset, Pipeline, PipelineCustomizedTemplate
from models.engine import db
from services.entities.knowledge_entities.rag_pipeline_entities import PipelineTemplateInfoEntity
from services.errors.rag_pipeline import RagPipelineResourceNotFoundError
from services.knowledge.dataset_access import DatasetAccessDeniedError
from services.rag_pipeline.dsl.errors import PipelineExportError, PipelineNotFoundError
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.controllers.rbac_introspection import rbac_checks
from tests.helpers.unit.model_factories import make_account


def _template_item() -> dict[str, object]:
    return {
        "id": "template-1",
        "name": "Template",
        "icon": {"icon": "book", "icon_type": "emoji", "icon_background": "#fff"},
        "description": "Description",
        "position": 1,
        "chunk_structure": "general",
    }


def _template_detail() -> dict[str, object]:
    return {
        "id": "template-1",
        "name": "Template",
        "icon_info": {"icon": "book", "icon_type": "emoji", "icon_background": "#fff"},
        "description": "Description",
        "chunk_structure": "general",
        "export_data": "dsl: value",
        "graph": {"nodes": [], "edges": [], "viewport": {"x": 0, "y": 0, "zoom": 1}},
    }


def _payload() -> dict[str, object]:
    return {
        "name": "Updated template",
        "description": "Updated description",
        "icon_info": {"icon": "book", "icon_type": "emoji", "icon_background": "#fff"},
    }


def _account() -> Account:
    return make_account(name="Test User", email="test@example.com")


def _pipeline() -> Pipeline:
    pipeline = Pipeline(tenant_id="tenant-1", name="Pipeline")
    pipeline.id = "pipeline-1"
    return pipeline


def _dataset() -> Dataset:
    dataset = Dataset(tenant_id="tenant-1", name="Dataset", created_by="account-1")
    dataset.id = "dataset-1"
    return dataset


@dataclass
class _DatasetAccessRecorder:
    error: DatasetAccessDeniedError | None = None
    calls: list[tuple[RequestContext, str]] = field(default_factory=list)

    def require_accessible(self, context: RequestContext, dataset_id: str) -> None:
        self.calls.append((context, dataset_id))
        if self.error is not None:
            raise self.error


class _DslExporter:
    """Stands for the exporter the handler hands on; the publish service is replaced, so nothing is exported."""


@dataclass(frozen=True)
class _PipelineDslServices:
    template_dsl: _DslExporter


@dataclass(frozen=True)
class _KnowledgeServices:
    datasets: _DatasetAccessRecorder
    pipeline_dsl: _PipelineDslServices


@dataclass(frozen=True)
class _ApplicationServices:
    knowledge: _KnowledgeServices


_DSL_EXPORTER = _DslExporter()


def _services_with_datasets(datasets: _DatasetAccessRecorder | None = None) -> _ApplicationServices:
    return _ApplicationServices(
        knowledge=_KnowledgeServices(
            datasets=datasets or _DatasetAccessRecorder(),
            pipeline_dsl=_PipelineDslServices(template_dsl=_DSL_EXPORTER),
        ),
    )


@pytest.fixture
def database_app() -> Iterator[Flask]:
    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
    db.init_app(app)

    with app.app_context():
        template_table = PipelineCustomizedTemplate.__table__
        assert isinstance(template_table, Table)
        template_table.create(db.engine)
        yield app


class TestPipelineTemplateListApi:
    def test_get_uses_query_defaults_and_serializes_nullable_fields(self, app: Flask, sqlite_engine: Engine) -> None:
        api = PipelineTemplateListApi()
        method = unwrap(api.get)
        tenant_id = "tenant-1"
        service_calls: list[tuple[str, str, str]] = []

        def get_pipeline_templates(
            *, type: str, language: str, current_tenant_id: str, session: Session
        ) -> dict[str, object]:
            del session
            service_calls.append((type, language, current_tenant_id))
            return {"pipeline_templates": [_template_item()]}

        with (
            Session(sqlite_engine) as session,
            app.test_request_context("/rag/pipeline/templates"),
            patch.object(module.RagPipelineService, "get_pipeline_templates", side_effect=get_pipeline_templates),
        ):
            response, status = method(api, PipelineTemplateListQuery(), session, tenant_id)

        assert status == 200
        assert service_calls == [("built-in", "en-US", tenant_id)]
        assert response == {
            "pipeline_templates": [
                {
                    **_template_item(),
                    "copyright": None,
                    "privacy_policy": None,
                }
            ]
        }

    def test_get_passes_explicit_query_to_service(self, app: Flask, sqlite_engine: Engine) -> None:
        api = PipelineTemplateListApi()
        method = unwrap(api.get)
        tenant_id = "tenant-1"
        service_calls: list[tuple[str, str, str]] = []

        def get_pipeline_templates(
            *, type: str, language: str, current_tenant_id: str, session: Session
        ) -> dict[str, object]:
            del session
            service_calls.append((type, language, current_tenant_id))
            return {"pipeline_templates": []}

        with (
            Session(sqlite_engine) as session,
            app.test_request_context("/rag/pipeline/templates?type=customized&language=ja-JP"),
            patch.object(module.RagPipelineService, "get_pipeline_templates", side_effect=get_pipeline_templates),
        ):
            response, status = method(
                api, PipelineTemplateListQuery(type="customized", language="ja-JP"), session, tenant_id
            )

        assert status == 200
        assert response == {"pipeline_templates": []}
        assert service_calls == [("customized", "ja-JP", tenant_id)]


class TestPipelineTemplateDetailApi:
    def test_get_serializes_template_detail(self, app: Flask, sqlite_engine: Engine) -> None:
        api = PipelineTemplateDetailApi()
        method = unwrap(api.get)
        service_calls: list[tuple[str, str, str]] = []

        def get_pipeline_template_detail(
            template_id: str, current_tenant_id: str, type: str, *, session: Session
        ) -> dict[str, object]:
            del session
            service_calls.append((template_id, current_tenant_id, type))
            return _template_detail()

        with (
            Session(sqlite_engine) as session,
            app.test_request_context("/rag/pipeline/templates/template-1?type=customized"),
            patch.object(
                module.RagPipelineService,
                "get_pipeline_template_detail",
                side_effect=get_pipeline_template_detail,
            ),
        ):
            response, status = method(
                api, PipelineTemplateDetailQuery(type="customized"), session, "tenant-1", "template-1"
            )

        assert status == 200
        assert response == {**_template_detail(), "created_by": None}
        assert service_calls == [("template-1", "tenant-1", "customized")]

    def test_get_raises_not_found_without_custom_response_body(self, app: Flask, sqlite_engine: Engine) -> None:
        api = PipelineTemplateDetailApi()
        method = unwrap(api.get)

        def get_pipeline_template_detail(
            template_id: str, current_tenant_id: str, type: str, *, session: Session
        ) -> None:
            del template_id, current_tenant_id, type, session

        with (
            Session(sqlite_engine) as session,
            app.test_request_context("/rag/pipeline/templates/missing"),
            patch.object(
                module.RagPipelineService,
                "get_pipeline_template_detail",
                side_effect=get_pipeline_template_detail,
            ),
            pytest.raises(NotFound),
        ):
            method(api, PipelineTemplateDetailQuery(), session, "tenant-1", "missing")


class TestCustomizedPipelineTemplateApi:
    def test_patch_validates_payload_and_returns_empty_204(self, app: Flask, unbound_session: Session) -> None:
        api = CustomizedPipelineTemplateApi()
        method = unwrap(api.patch)
        payload = _payload()
        account = _account()
        tenant_id = "tenant-1"
        service_calls: list[tuple[str, PipelineTemplateInfoEntity, Account, str]] = []

        def update_template(
            template_id: str,
            template_info: PipelineTemplateInfoEntity,
            current_user: Account,
            current_tenant_id: str,
            *,
            session: Session,
        ) -> None:
            assert session is unbound_session
            service_calls.append((template_id, template_info, current_user, current_tenant_id))

        with (
            app.test_request_context("/rag/pipeline/customized/templates/template-1", method="PATCH", json=payload),
            patch.object(type(console_ns), "payload", new_callable=PropertyMock, return_value=payload),
            patch.object(module.RagPipelineService, "update_customized_pipeline_template", side_effect=update_template),
        ):
            response, status = method(
                api,
                CustomizedPipelineTemplatePayload.model_validate(payload),
                unbound_session,
                tenant_id,
                account,
                "template-1",
            )

        assert (response, status) == ("", 204)
        assert len(service_calls) == 1
        template_id, template_info, current_user, current_tenant_id = service_calls[0]
        assert template_id == "template-1"
        assert current_user is account
        assert current_tenant_id == tenant_id
        assert template_info.name == "Updated template"
        assert template_info.description == "Updated description"
        assert template_info.icon_info.model_dump() == {
            "icon": "book",
            "icon_background": "#fff",
            "icon_type": "emoji",
            "icon_url": None,
        }

    def test_patch_defaults_missing_icon_info_before_service_call(self, app: Flask, unbound_session: Session) -> None:
        api = CustomizedPipelineTemplateApi()
        method = unwrap(api.patch)
        payload: dict[str, object] = {
            "name": "Updated template",
            "description": "Updated description",
        }
        account = _account()
        tenant_id = "tenant-1"
        service_calls: list[tuple[str, PipelineTemplateInfoEntity, Account, str]] = []

        def update_template(
            template_id: str,
            template_info: PipelineTemplateInfoEntity,
            current_user: Account,
            current_tenant_id: str,
            *,
            session: Session,
        ) -> None:
            assert session is unbound_session
            service_calls.append((template_id, template_info, current_user, current_tenant_id))

        with (
            app.test_request_context("/rag/pipeline/customized/templates/template-1", method="PATCH", json=payload),
            patch.object(type(console_ns), "payload", new_callable=PropertyMock, return_value=payload),
            patch.object(module.RagPipelineService, "update_customized_pipeline_template", side_effect=update_template),
        ):
            response, status = method(
                api,
                CustomizedPipelineTemplatePayload.model_validate(payload),
                unbound_session,
                tenant_id,
                account,
                "template-1",
            )

        assert (response, status) == ("", 204)
        assert len(service_calls) == 1
        template_id, template_info, current_user, current_tenant_id = service_calls[0]
        assert template_id == "template-1"
        assert current_user is account
        assert current_tenant_id == tenant_id
        assert template_info.icon_info.model_dump() == {
            "icon": "",
            "icon_background": None,
            "icon_type": None,
            "icon_url": None,
        }

    def test_delete_returns_empty_204(self, app: Flask, unbound_session: Session) -> None:
        api = CustomizedPipelineTemplateApi()
        method = unwrap(api.delete)
        tenant_id = "tenant-1"
        deleted_templates: list[tuple[str, str]] = []

        def delete_template(template_id: str, current_tenant_id: str, *, session: Session) -> None:
            assert session is unbound_session
            deleted_templates.append((template_id, current_tenant_id))

        with (
            app.test_request_context("/rag/pipeline/customized/templates/template-1", method="DELETE"),
            patch.object(module.RagPipelineService, "delete_customized_pipeline_template", side_effect=delete_template),
        ):
            response, status = method(api, unbound_session, tenant_id, "template-1")

        assert (response, status) == ("", 204)
        assert deleted_templates == [("template-1", tenant_id)]

    @pytest.mark.parametrize("sqlite_session", [(PipelineCustomizedTemplate,)], indirect=True)
    def test_post_exports_yaml_from_orm_template(self, app: Flask, sqlite_session: Session) -> None:
        api = CustomizedPipelineTemplateApi()
        method = unwrap(api.post)
        template = PipelineCustomizedTemplate(
            tenant_id="00000000-0000-0000-0000-000000000001",
            name="Template",
            description="Description",
            chunk_structure="general",
            icon={"icon": "book", "icon_type": "emoji", "icon_background": "#fff"},
            position=1,
            yaml_content="dsl: value",
            install_count=0,
            language="en-US",
            created_by="00000000-0000-0000-0000-000000000002",
        )
        template.id = "template-1"
        sqlite_session.add(template)
        sqlite_session.commit()

        with app.test_request_context("/rag/pipeline/customized/templates/template-1", method="POST"):
            response, status = method(
                api,
                sqlite_session,
                "00000000-0000-0000-0000-000000000001",
                "template-1",
            )

        assert status == 200
        assert response == {"data": "dsl: value"}

    @pytest.mark.parametrize("sqlite_session", [(PipelineCustomizedTemplate,)], indirect=True)
    def test_post_returns_not_found_for_other_tenant(self, app: Flask, sqlite_session: Session) -> None:
        api = CustomizedPipelineTemplateApi()
        method = unwrap(api.post)
        template = PipelineCustomizedTemplate(
            tenant_id="00000000-0000-0000-0000-000000000002",
            name="Other tenant template",
            description="Description",
            chunk_structure="general",
            icon={},
            position=1,
            yaml_content="secret: value",
            install_count=0,
            language="en-US",
            created_by="00000000-0000-0000-0000-000000000003",
        )
        template.id = "template-1"
        sqlite_session.add(template)
        sqlite_session.commit()

        with (
            app.test_request_context("/rag/pipeline/customized/templates/template-1", method="POST"),
            pytest.raises(NotFound, match="Customized pipeline template not found"),
        ):
            method(
                api,
                sqlite_session,
                "00000000-0000-0000-0000-000000000001",
                "template-1",
            )


class TestPublishCustomizedPipelineTemplateApi:
    def test_post_uses_pipeline_release_rbac_scene(self) -> None:
        [check] = rbac_checks(PublishCustomizedPipelineTemplateApi.post)
        assert check.scene == module.RBACPermission.DATASET_PIPELINE_RELEASE

    def test_post_validates_payload_and_returns_empty_204(self, unbound_session: Session) -> None:
        api = PublishCustomizedPipelineTemplateApi()
        method = unwrap(api.post)
        payload = _payload()
        account = _account()
        pipeline = _pipeline()
        dataset = _dataset()
        datasets = _DatasetAccessRecorder()

        with (
            config_overrides_context(RBAC_ENABLED=True),
            patch.object(module, "get_pipeline_dataset", return_value=dataset),
            patch.object(
                module,
                "application_services",
                return_value=_services_with_datasets(datasets),
            ),
            patch.object(module.RagPipelineService, "publish_customized_pipeline_template") as publish,
        ):
            response, status = method(
                api, CustomizedPipelineTemplatePayload.model_validate(payload), unbound_session, account, pipeline
            )

        assert (response, status) == ("", 204)
        publish.assert_called_once_with(
            pipeline, dataset, payload, account, session=unbound_session, context=ANY, dsl_export=_DSL_EXPORTER
        )
        context = publish.call_args.kwargs["context"]
        assert (context.account_id, context.active_workspace_id) == (account.id, pipeline.tenant_id)
        assert datasets.calls == []

    @pytest.mark.parametrize(
        ("payload", "expected_icon_info"),
        [
            (
                {"name": "Published template", "description": "Description"},
                {"icon": "", "icon_background": None, "icon_type": None, "icon_url": None},
            ),
            ({"name": "Published template", "description": "Description", "icon_info": {}}, {}),
        ],
    )
    def test_post_preserves_valid_icon_info(
        self,
        payload: dict[str, object],
        expected_icon_info: dict[str, object | None],
        unbound_session: Session,
    ) -> None:
        api = PublishCustomizedPipelineTemplateApi()
        method = unwrap(api.post)
        account = _account()
        pipeline = _pipeline()
        dataset = _dataset()

        with (
            config_overrides_context(RBAC_ENABLED=True),
            patch.object(module, "get_pipeline_dataset", return_value=dataset),
            patch.object(module, "application_services", return_value=_services_with_datasets()),
            patch.object(module.RagPipelineService, "publish_customized_pipeline_template") as publish,
        ):
            response, status = method(
                api, CustomizedPipelineTemplatePayload.model_validate(payload), unbound_session, account, pipeline
            )

        assert (response, status) == ("", 204)
        publish.assert_called_once_with(
            pipeline, dataset, ANY, account, session=unbound_session, context=ANY, dsl_export=_DSL_EXPORTER
        )
        assert publish.call_args.args[2]["icon_info"] == expected_icon_info

    @pytest.mark.parametrize(
        "failure",
        [RagPipelineResourceNotFoundError("Workflow not found"), PipelineNotFoundError("Workflow not found")],
        ids=["workflow", "pipeline"],
    )
    def test_post_translates_missing_owned_resource_to_not_found(
        self, unbound_session: Session, failure: Exception
    ) -> None:
        api = PublishCustomizedPipelineTemplateApi()
        method = unwrap(api.post)
        payload = _payload()

        with (
            config_overrides_context(RBAC_ENABLED=True),
            patch.object(module, "get_pipeline_dataset", return_value=_dataset()),
            patch.object(module, "application_services", return_value=_services_with_datasets()),
            patch.object(module.RagPipelineService, "publish_customized_pipeline_template", side_effect=failure),
            pytest.raises(NotFound, match="Workflow not found"),
        ):
            method(
                api, CustomizedPipelineTemplatePayload.model_validate(payload), unbound_session, _account(), _pipeline()
            )

    def test_post_reports_a_pipeline_that_cannot_be_exported_as_an_invalid_argument(
        self, unbound_session: Session
    ) -> None:
        api = PublishCustomizedPipelineTemplateApi()
        method = unwrap(api.post)

        with (
            config_overrides_context(RBAC_ENABLED=True),
            patch.object(module, "get_pipeline_dataset", return_value=_dataset()),
            patch.object(module, "application_services", return_value=_services_with_datasets()),
            patch.object(
                module.RagPipelineService,
                "publish_customized_pipeline_template",
                side_effect=PipelineExportError("Missing draft workflow configuration, please check."),
            ),
            pytest.raises(InvalidArgumentError) as error,
        ):
            method(
                api,
                CustomizedPipelineTemplatePayload.model_validate(_payload()),
                unbound_session,
                _account(),
                _pipeline(),
            )

        assert error.value.description == "Missing draft workflow configuration, please check."

    def test_post_allows_legacy_dataset_operator_after_dataset_acl(self, unbound_session: Session) -> None:
        api = PublishCustomizedPipelineTemplateApi()
        method = unwrap(api.post)
        account = _account()
        account.role = TenantAccountRole.DATASET_OPERATOR
        pipeline = _pipeline()
        dataset = _dataset()
        datasets = _DatasetAccessRecorder()
        payload = _payload()

        with (
            config_overrides_context(RBAC_ENABLED=False),
            patch.object(module, "get_pipeline_dataset", return_value=dataset),
            patch.object(
                module,
                "application_services",
                return_value=_services_with_datasets(datasets),
            ),
            patch.object(module.RagPipelineService, "publish_customized_pipeline_template") as publish,
        ):
            response = method(
                api, CustomizedPipelineTemplatePayload.model_validate(payload), unbound_session, account, pipeline
            )

        assert response == ("", 204)
        [(context, dataset_id)] = datasets.calls
        assert (context.account_id, context.active_workspace_id, dataset_id) == (
            account.id,
            pipeline.tenant_id,
            dataset.id,
        )
        publish.assert_called_once_with(
            pipeline, dataset, payload, account, session=unbound_session, context=ANY, dsl_export=_DSL_EXPORTER
        )
        context = publish.call_args.kwargs["context"]
        assert (context.account_id, context.active_workspace_id) == (account.id, pipeline.tenant_id)

    def test_post_rejects_legacy_non_editor_before_dataset_acl(self, unbound_session: Session) -> None:
        api = PublishCustomizedPipelineTemplateApi()
        method = unwrap(api.post)
        account = _account()
        account.role = TenantAccountRole.NORMAL
        datasets = _DatasetAccessRecorder()

        with (
            config_overrides_context(RBAC_ENABLED=False),
            patch.object(module, "get_pipeline_dataset", return_value=_dataset()),
            patch.object(
                module,
                "application_services",
                return_value=_services_with_datasets(datasets),
            ),
            patch.object(module.RagPipelineService, "publish_customized_pipeline_template") as publish,
            pytest.raises(Forbidden),
        ):
            method(
                api, CustomizedPipelineTemplatePayload.model_validate(_payload()), unbound_session, account, _pipeline()
            )

        assert datasets.calls == []
        publish.assert_not_called()

    def test_post_rejects_legacy_dataset_acl_before_publish(self, unbound_session: Session) -> None:
        api = PublishCustomizedPipelineTemplateApi()
        method = unwrap(api.post)
        account = _account()
        account.role = TenantAccountRole.EDITOR
        datasets = _DatasetAccessRecorder(error=DatasetAccessDeniedError("Dataset is private"))

        with (
            config_overrides_context(RBAC_ENABLED=False),
            patch.object(module, "get_pipeline_dataset", return_value=_dataset()),
            patch.object(
                module,
                "application_services",
                return_value=_services_with_datasets(datasets),
            ),
            patch.object(module.RagPipelineService, "publish_customized_pipeline_template") as publish,
            pytest.raises(Forbidden, match="Dataset is private"),
        ):
            method(
                api, CustomizedPipelineTemplatePayload.model_validate(_payload()), unbound_session, account, _pipeline()
            )

        publish.assert_not_called()

    def test_post_rejects_missing_legacy_dataset_before_publish(self, unbound_session: Session) -> None:
        api = PublishCustomizedPipelineTemplateApi()
        method = unwrap(api.post)
        account = _account()
        account.role = TenantAccountRole.EDITOR
        datasets = _DatasetAccessRecorder()

        with (
            config_overrides_context(RBAC_ENABLED=False),
            patch.object(module, "get_pipeline_dataset", return_value=None),
            patch.object(
                module,
                "application_services",
                return_value=_services_with_datasets(datasets),
            ),
            patch.object(module.RagPipelineService, "publish_customized_pipeline_template") as publish,
            pytest.raises(NotFound, match="Dataset not found"),
        ):
            method(
                api, CustomizedPipelineTemplatePayload.model_validate(_payload()), unbound_session, account, _pipeline()
            )

        assert datasets.calls == []
        publish.assert_not_called()
