from inspect import unwrap
from unittest.mock import ANY, MagicMock, patch

import pytest
from flask import Flask
from sqlalchemy.orm import Session

from controllers.common.errors import NotFoundError
from controllers.console import console_ns
from controllers.console.datasets.rag_pipeline.datasource_content_preview import (
    DataSourceContentPreviewApi,
    DatasourceContentPreviewPayload,
)
from models import Account
from models.dataset import Pipeline
from services.data_source.credential_gateway import DatasourceCredentialNotFoundError
from services.rag_pipeline.rag_pipeline import RagPipelineService


def make_account() -> Account:
    account = Account(name="Test User", email="user@example.com")
    account.id = "account-1"
    return account


class TestDataSourceContentPreviewApi:
    def _valid_payload(self) -> dict[str, object]:
        return {
            "inputs": {"query": "hello"},
            "datasource_type": "notion",
            "credential_id": "cred-1",
        }

    def test_post_success(self, app: Flask, unbound_session: Session) -> None:
        api = DataSourceContentPreviewApi()
        method = unwrap(api.post)

        payload = self._valid_payload()

        pipeline = Pipeline(tenant_id="tenant-id", name="Test Pipeline")
        node_id = "node-1"
        account = make_account()

        preview_result = {"content": "preview data"}

        service_instance = MagicMock()
        service_instance.run_datasource_node_preview.return_value = preview_result

        with (
            app.test_request_context("/", json=payload),
            patch.object(type(console_ns), "payload", payload),
            patch(
                "controllers.console.datasets.rag_pipeline.datasource_content_preview.build_rag_pipeline_service",
                return_value=service_instance,
            ) as service_cls,
        ):
            req_data = DatasourceContentPreviewPayload.model_validate(payload)
            response, status = method(api, req_data, unbound_session, account, pipeline, node_id)

        service_cls.assert_called_once_with(session=unbound_session)
        service_instance.run_datasource_node_preview.assert_called_once_with(
            pipeline=pipeline,
            node_id=node_id,
            user_inputs=payload["inputs"],
            account=account,
            datasource_type=payload["datasource_type"],
            is_published=True,
            credential_id=payload["credential_id"],
            datasource_providers=ANY,
        )
        assert status == 200
        assert response == preview_result

    def test_unavailable_preview_credential_maps_to_not_found(
        self, app: Flask, unbound_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def unavailable(*_args: object, **_kwargs: object) -> None:
            raise DatasourceCredentialNotFoundError()

        monkeypatch.setattr(RagPipelineService, "run_datasource_node_preview", unavailable)
        payload = DatasourceContentPreviewPayload.model_validate(self._valid_payload())
        api = DataSourceContentPreviewApi()
        with app.test_request_context("/"), pytest.raises(NotFoundError) as error:
            unwrap(api.post)(
                api, payload, unbound_session, make_account(), Pipeline(tenant_id="tenant-id", name="Test"), "node-1"
            )
        assert error.value.code == 404
        assert error.value.description == "Credential not found"

    def test_post_invalid_payload(self, app: Flask, unbound_session: Session) -> None:
        api = DataSourceContentPreviewApi()
        method = unwrap(api.post)

        payload = {
            "inputs": {"query": "hello"},
            # datasource_type missing
        }

        pipeline = Pipeline(tenant_id="tenant-id", name="Test Pipeline")
        account = make_account()

        with (
            app.test_request_context("/", json=payload),
            patch.object(type(console_ns), "payload", payload),
        ):
            with pytest.raises(ValueError, match=r"datasource_type\n\s+Field required"):
                method(
                    api,
                    DatasourceContentPreviewPayload.model_validate(payload),
                    unbound_session,
                    account,
                    pipeline,
                    "node-1",
                )

    def test_post_without_credential_id(self, app: Flask, unbound_session: Session) -> None:
        api = DataSourceContentPreviewApi()
        method = unwrap(api.post)

        payload = {
            "inputs": {"query": "hello"},
            "datasource_type": "notion",
            "credential_id": None,
        }

        pipeline = Pipeline(tenant_id="tenant-id", name="Test Pipeline")
        account = make_account()

        service_instance = MagicMock()
        service_instance.run_datasource_node_preview.return_value = {"ok": True}

        with (
            app.test_request_context("/", json=payload),
            patch.object(type(console_ns), "payload", payload),
            patch(
                "controllers.console.datasets.rag_pipeline.datasource_content_preview.build_rag_pipeline_service",
                return_value=service_instance,
            ),
        ):
            req_data = DatasourceContentPreviewPayload.model_validate(payload)
            response, status = method(api, req_data, unbound_session, account, pipeline, "node-1")

        service_instance.run_datasource_node_preview.assert_called_once()
        assert status == 200
        assert response == {"ok": True}
