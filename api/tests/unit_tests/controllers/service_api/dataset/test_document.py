"""Unit tests for the Service API document HTTP adapter."""

import io
import json
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

import pytest
from flask import Flask
from pydantic import ValidationError

from controllers.common.errors import NoFileUploadedError, NotFoundError
from controllers.service_api.app.error import (
    ProviderModelCurrentlyNotSupportError,
    ProviderNotInitializeError,
    ProviderQuotaExceededError,
)
from controllers.service_api.dataset import document as document_module
from controllers.service_api.dataset.document import (
    DeprecatedDocumentAddByTextApi,
    DeprecatedDocumentUpdateByFileApi,
    DeprecatedDocumentUpdateByTextApi,
    DocumentAddByFileApi,
    DocumentAddByTextApi,
    DocumentApi,
    DocumentBatchDownloadZipApi,
    DocumentDownloadApi,
    DocumentIndexingStatusApi,
    DocumentListApi,
    DocumentUpdateByTextApi,
)
from controllers.service_api.dataset.error import ArchivedDocumentImmutableError
from core.rag.index_processor.constant.index_type import IndexStructureType
from enums.knowledge import KnowledgeProviderFailure
from fields.service_api.document import DocumentListQuery, DocumentTextCreatePayload, DocumentTextUpdate
from libs.exception import BaseHTTPException
from machinery.context import RequestContext
from services.knowledge.dataset_access import DatasetAccessDeniedError, DatasetNotFoundError
from services.knowledge.documents.application import (
    DocumentArchivedError,
    DocumentNotFoundError,
    DocumentProviderError,
    DocumentUploadError,
    DocumentUploadFailure,
)
from services.knowledge.documents.contracts import DocumentListFilter, DocumentZip


def _document(document_id: str = "document-id") -> dict[str, object]:
    return {"id": document_id, "name": "Document", "data_source_detail_dict": {}}


@dataclass
class RecordingDocuments:
    responses: dict[str, object] = field(default_factory=dict)
    errors: dict[str, Exception] = field(default_factory=dict)
    calls: list[tuple[str, RequestContext, dict[str, object]]] = field(default_factory=list)

    def _invoke(self, method: str, context: RequestContext, arguments: dict[str, object]) -> object:
        self.calls.append((method, context, arguments))
        if error := self.errors.get(method):
            raise error
        return self.responses[method]

    def create_by_text(
        self,
        context: RequestContext,
        *,
        dataset_id: str,
        name: str,
        text: str,
        settings: Mapping[str, object],
    ) -> dict[str, object]:
        result = self._invoke(
            "create_by_text",
            context,
            {"dataset_id": dataset_id, "name": name, "text": text, "settings": dict(settings)},
        )
        assert isinstance(result, dict)
        return result

    def update_by_text(
        self,
        context: RequestContext,
        *,
        dataset_id: str,
        document_id: str,
        settings: Mapping[str, object],
    ) -> dict[str, object]:
        result = self._invoke(
            "update_by_text",
            context,
            {"dataset_id": dataset_id, "document_id": document_id, "settings": dict(settings)},
        )
        assert isinstance(result, dict)
        return result

    def rename_document(
        self,
        context: RequestContext,
        *,
        dataset_id: str,
        document_id: str,
        name: str,
    ) -> dict[str, object]:
        result = self._invoke(
            "rename_document",
            context,
            {"dataset_id": dataset_id, "document_id": document_id, "name": name},
        )
        assert isinstance(result, dict)
        return result

    def create_by_file(
        self,
        context: RequestContext,
        *,
        dataset_id: str,
        filename: str,
        content: bytes,
        mimetype: str,
        settings: Mapping[str, object],
        attribute_to_dataset_creator: bool = False,
    ) -> dict[str, object]:
        result = self._invoke(
            "create_by_file",
            context,
            {
                "dataset_id": dataset_id,
                "filename": filename,
                "content": content,
                "mimetype": mimetype,
                "settings": dict(settings),
                "attribute_to_dataset_creator": attribute_to_dataset_creator,
            },
        )
        assert isinstance(result, dict)
        return result

    def update_by_file(
        self,
        context: RequestContext,
        *,
        dataset_id: str,
        document_id: str,
        filename: str | None,
        content: bytes | None,
        mimetype: str | None,
        settings: Mapping[str, object],
        attribute_to_dataset_creator: bool = False,
    ) -> dict[str, object]:
        result = self._invoke(
            "update_by_file",
            context,
            {
                "dataset_id": dataset_id,
                "document_id": document_id,
                "filename": filename,
                "content": content,
                "mimetype": mimetype,
                "settings": dict(settings),
                "attribute_to_dataset_creator": attribute_to_dataset_creator,
            },
        )
        assert isinstance(result, dict)
        return result

    def get_batch_indexing_status(self, context: RequestContext, *, dataset_id: str, batch: str) -> dict[str, object]:
        result = self._invoke("get_batch_indexing_status", context, {"dataset_id": dataset_id, "batch": batch})
        assert isinstance(result, dict)
        return result

    @contextmanager
    def build_download_zip(
        self, context: RequestContext, *, dataset_id: str, document_ids: Sequence[str]
    ) -> Generator[DocumentZip]:
        archive = self._invoke(
            "build_download_zip", context, {"dataset_id": dataset_id, "document_ids": list(document_ids)}
        )
        assert isinstance(archive, DocumentZip)
        try:
            yield archive
        finally:
            Path(archive.path).unlink()

    def list_documents(
        self, context: RequestContext, *, dataset_id: str, query: DocumentListFilter
    ) -> dict[str, object]:
        result = self._invoke("list_documents", context, {"dataset_id": dataset_id, "query": query})
        assert isinstance(result, dict)
        return result

    def get_document(
        self,
        context: RequestContext,
        *,
        dataset_id: str,
        document_id: str,
        metadata_only: bool,
    ) -> dict[str, object]:
        result = self._invoke(
            "get_document",
            context,
            {"dataset_id": dataset_id, "document_id": document_id, "metadata_only": metadata_only},
        )
        assert isinstance(result, dict)
        return result

    def delete_unarchived_document(self, context: RequestContext, *, dataset_id: str, document_id: str) -> None:
        self._invoke("delete_unarchived_document", context, {"dataset_id": dataset_id, "document_id": document_id})

    def get_download_url(self, context: RequestContext, *, dataset_id: str, document_id: str) -> str:
        result = self._invoke("get_download_url", context, {"dataset_id": dataset_id, "document_id": document_id})
        assert isinstance(result, str)
        return result


@dataclass(frozen=True)
class KnowledgeServices:
    documents: RecordingDocuments


@dataclass(frozen=True)
class ApplicationServices:
    knowledge: KnowledgeServices


@pytest.fixture
def request_context() -> RequestContext:
    return RequestContext(
        request_id="request-id",
        trace_id="trace-id",
        account_id="account-id",
        active_workspace_id="workspace-id",
        remote_ip="127.0.0.1",
    )


@pytest.fixture
def documents(monkeypatch: pytest.MonkeyPatch) -> RecordingDocuments:
    service = RecordingDocuments()
    registry = ApplicationServices(knowledge=KnowledgeServices(documents=service))
    monkeypatch.setattr(document_module, "application_services", lambda: registry)
    return service


class TestDocumentPayloads:
    def test_create_payload_defaults(self) -> None:
        payload = DocumentTextCreatePayload(name="Document", text="content")

        assert payload.doc_form == IndexStructureType.PARAGRAPH_INDEX
        assert payload.doc_language == "English"
        assert payload.indexing_technique is None

    def test_create_payload_rejects_unknown_document_form(self) -> None:
        with pytest.raises(ValidationError, match="Invalid doc_form"):
            DocumentTextCreatePayload(name="Document", text="content", doc_form="unknown")  # type: ignore[arg-type]

    def test_update_requires_name_when_text_is_present(self) -> None:
        with pytest.raises(ValidationError, match="name is required"):
            DocumentTextUpdate(text="replacement")

    def test_update_allows_settings_without_text(self) -> None:
        payload = DocumentTextUpdate(doc_language="French")

        assert payload.text is None
        assert payload.name is None

    def test_list_query_defaults(self) -> None:
        query = DocumentListQuery()

        assert query.page == 1
        assert query.limit == 20
        assert query.keyword is None
        assert query.status is None


class TestDocumentControllerDelegation:
    def test_create_by_text_parses_input_and_delegates(
        self, app: Flask, documents: RecordingDocuments, request_context: RequestContext
    ) -> None:
        dataset_id = uuid4()
        documents.responses["create_by_text"] = {"documents": [_document()], "batch": "batch-id"}

        with app.test_request_context(
            json={
                "name": "Guide",
                "text": "content",
                "doc_language": "French",
                "indexing_technique": "economy",
            }
        ):
            body, status = DocumentAddByTextApi().post(request_context, dataset_id)

        assert status == 200
        assert body["document"]["id"] == "document-id"
        assert body["batch"] == "batch-id"
        method, used_context, arguments = documents.calls[-1]
        assert method == "create_by_text"
        assert used_context is request_context
        assert arguments["dataset_id"] == str(dataset_id)
        assert arguments["name"] == "Guide"
        assert arguments["text"] == "content"
        settings = arguments["settings"]
        assert isinstance(settings, dict)
        assert settings["doc_language"] == "French"
        assert "doc_form" not in settings

    def test_update_by_text_delegates_document_identity(
        self, app: Flask, documents: RecordingDocuments, request_context: RequestContext
    ) -> None:
        dataset_id, document_id = uuid4(), uuid4()
        documents.responses["update_by_text"] = {"documents": [_document(str(document_id))], "batch": "batch-id"}

        with app.test_request_context(json={"name": "Renamed", "text": "replacement"}):
            body, status = DocumentUpdateByTextApi().post(request_context, dataset_id, document_id)

        assert status == 200
        assert body["document"]["id"] == str(document_id)
        _, _, arguments = documents.calls[-1]
        assert arguments == {
            "dataset_id": str(dataset_id),
            "document_id": str(document_id),
            "settings": {
                "name": "Renamed",
                "text": "replacement",
            },
        }

    def test_name_only_update_uses_metadata_rename_without_indexing(
        self, app: Flask, documents: RecordingDocuments, request_context: RequestContext
    ) -> None:
        dataset_id, document_id = uuid4(), uuid4()
        documents.responses["rename_document"] = {**_document(str(document_id)), "name": "Renamed"}

        with app.test_request_context(
            json={"name": "Renamed", "text": None, "process_rule": None, "retrieval_model": None}
        ):
            body, status = DocumentUpdateByTextApi().post(request_context, dataset_id, document_id)

        assert status == 200
        assert body["document"]["id"] == str(document_id)
        assert body["document"]["name"] == "Renamed"
        assert body["batch"] == ""
        method, used_context, arguments = documents.calls[-1]
        assert method == "rename_document"
        assert used_context is request_context
        assert arguments == {
            "dataset_id": str(dataset_id),
            "document_id": str(document_id),
            "name": "Renamed",
        }

    def test_deprecated_name_only_update_ignores_explicit_null_text(
        self, app: Flask, documents: RecordingDocuments, request_context: RequestContext
    ) -> None:
        dataset_id, document_id = uuid4(), uuid4()
        documents.responses["rename_document"] = {**_document(str(document_id)), "name": "Renamed"}

        with app.test_request_context(json={"name": "Renamed", "text": None}):
            body, status = DeprecatedDocumentUpdateByTextApi().post(request_context, dataset_id, document_id)

        assert status == 200
        assert body["document"]["name"] == "Renamed"
        assert body["batch"] == ""
        assert documents.calls[-1][0] == "rename_document"

    def test_empty_text_is_a_content_update_not_a_metadata_rename(
        self, app: Flask, documents: RecordingDocuments, request_context: RequestContext
    ) -> None:
        dataset_id, document_id = uuid4(), uuid4()
        documents.responses["update_by_text"] = {"documents": [_document(str(document_id))], "batch": "batch-id"}

        with app.test_request_context(json={"name": "Cleared", "text": ""}):
            body, status = DocumentUpdateByTextApi().post(request_context, dataset_id, document_id)

        assert status == 200
        assert body["batch"] == "batch-id"
        assert documents.calls[-1][0] == "update_by_text"
        settings = documents.calls[-1][2]["settings"]
        assert isinstance(settings, dict)
        assert settings["text"] == ""

    def test_false_and_zero_retrieval_values_are_not_treated_as_absent(
        self, app: Flask, documents: RecordingDocuments, request_context: RequestContext
    ) -> None:
        dataset_id, document_id = uuid4(), uuid4()
        documents.responses["update_by_text"] = {"documents": [_document(str(document_id))], "batch": "batch-id"}
        retrieval_model = {
            "search_method": "semantic_search",
            "reranking_enable": False,
            "top_k": 0,
            "score_threshold_enabled": False,
        }

        with app.test_request_context(json={"name": "Renamed", "retrieval_model": retrieval_model}):
            _, status = DocumentUpdateByTextApi().post(request_context, dataset_id, document_id)

        assert status == 200
        assert documents.calls[-1][0] == "update_by_text"
        settings = documents.calls[-1][2]["settings"]
        assert isinstance(settings, dict)
        assert settings["retrieval_model"] == retrieval_model

    def test_create_by_file_parses_multipart_input(
        self, app: Flask, documents: RecordingDocuments, request_context: RequestContext
    ) -> None:
        dataset_id = uuid4()
        documents.responses["create_by_file"] = {"documents": [_document()], "batch": "batch-id"}

        with app.test_request_context(
            method="POST",
            data={
                "data": json.dumps({"doc_language": "Japanese", "indexing_technique": "economy"}),
                "file": (io.BytesIO(b"file contents"), "guide.txt", "text/plain"),
            },
            content_type="multipart/form-data",
        ):
            _, status = DocumentAddByFileApi().post(request_context, dataset_id)

        assert status == 200
        method, used_context, arguments = documents.calls[-1]
        assert method == "create_by_file"
        assert used_context is request_context
        assert arguments == {
            "dataset_id": str(dataset_id),
            "filename": "guide.txt",
            "content": b"file contents",
            "mimetype": "text/plain",
            "settings": {"doc_language": "Japanese", "indexing_technique": "economy"},
            "attribute_to_dataset_creator": True,
        }

    def test_create_by_file_requires_upload(
        self, app: Flask, documents: RecordingDocuments, request_context: RequestContext
    ) -> None:
        with app.test_request_context(method="POST", data={}, content_type="multipart/form-data"):
            with pytest.raises(NoFileUploadedError):
                DocumentAddByFileApi().post(request_context, uuid4())

        assert documents.calls == []

    def test_create_by_file_preserves_invalid_param_for_unsupported_type(
        self, app: Flask, documents: RecordingDocuments, request_context: RequestContext
    ) -> None:
        documents.errors["create_by_file"] = DocumentUploadError(
            "File type not allowed.", kind=DocumentUploadFailure.UNSUPPORTED
        )

        with app.test_request_context(
            method="POST",
            data={"file": (io.BytesIO(b"contents"), "guide.exe", "application/octet-stream")},
            content_type="multipart/form-data",
        ):
            with pytest.raises(ValueError, match="File type not allowed"):
                DocumentAddByFileApi().post(request_context, uuid4())

    @pytest.mark.parametrize(
        ("kind", "error_type", "error_code"),
        [
            (KnowledgeProviderFailure.UNINITIALIZED, ProviderNotInitializeError, "provider_not_initialize"),
            (KnowledgeProviderFailure.QUOTA, ProviderQuotaExceededError, "provider_quota_exceeded"),
            (
                KnowledgeProviderFailure.UNSUPPORTED,
                ProviderModelCurrentlyNotSupportError,
                "model_currently_not_support",
            ),
        ],
    )
    def test_create_maps_provider_failures_to_stable_400_contract(
        self,
        app: Flask,
        documents: RecordingDocuments,
        request_context: RequestContext,
        kind: KnowledgeProviderFailure,
        error_type: type[BaseHTTPException],
        error_code: str,
    ) -> None:
        documents.errors["create_by_text"] = DocumentProviderError("provider failed", kind=kind)

        with app.test_request_context(json={"name": "Guide", "text": "content", "indexing_technique": "economy"}):
            with pytest.raises(error_type) as raised:
                DocumentAddByTextApi().post(request_context, uuid4())

        error = raised.value
        assert error.code == 400
        assert error.error_code == error_code

    def test_list_translates_query_to_domain_contract(
        self, app: Flask, documents: RecordingDocuments, request_context: RequestContext
    ) -> None:
        dataset_id = uuid4()
        documents.responses["list_documents"] = {
            "data": [
                {
                    **_document(),
                    "enabled": True,
                    "error": "provider unavailable",
                }
            ],
            "has_more": False,
            "limit": 5,
            "total": 1,
            "page": 2,
        }

        with app.test_request_context("/?page=2&limit=5&keyword=guide&status=available"):
            result = DocumentListApi().get(request_context, dataset_id)

        assert result["data"][0]["id"] == "document-id"
        assert result["data"][0]["enabled"] is True
        assert result["data"][0]["error"] == "provider unavailable"
        _, used_context, arguments = documents.calls[-1]
        assert used_context is request_context
        assert arguments == {
            "dataset_id": str(dataset_id),
            "query": DocumentListFilter(page=2, limit=5, search="guide", status="available"),
        }

    def test_metadata_only_detail_uses_application_result(
        self, app: Flask, documents: RecordingDocuments, request_context: RequestContext
    ) -> None:
        dataset_id, document_id = uuid4(), uuid4()
        metadata: list[dict[str, object]] = []
        documents.responses["get_document"] = {
            "id": str(document_id),
            "doc_type": "book",
            "doc_metadata": metadata,
        }

        with app.test_request_context("/?metadata=only"):
            result = DocumentApi().get(request_context, dataset_id, document_id)

        assert result == {"id": str(document_id), "doc_type": "book", "doc_metadata": metadata}
        assert documents.calls[-1][2]["metadata_only"] is True

    def test_full_detail_serializes_missing_process_rule_as_empty_object(
        self, app: Flask, documents: RecordingDocuments, request_context: RequestContext
    ) -> None:
        dataset_id, document_id = uuid4(), uuid4()
        empty_source: dict[str, object] = {}
        documents.responses["get_document"] = {
            "id": str(document_id),
            "data_source_detail_dict": empty_source,
            "document_process_rule": None,
            "enabled": False,
            "error": "vector cleanup failed",
        }

        with app.test_request_context("/"):
            result = DocumentApi().get(request_context, dataset_id, document_id)

        assert result["data_source_info"] == {}
        assert result["document_process_rule"] == {}
        assert result["enabled"] is False
        assert result["error"] == "vector cleanup failed"

    def test_domain_not_found_is_mapped_at_http_boundary(
        self, documents: RecordingDocuments, request_context: RequestContext
    ) -> None:
        documents.errors["delete_unarchived_document"] = DocumentNotFoundError("Document not found.")

        with pytest.raises(NotFoundError) as raised:
            DocumentApi().delete(request_context, uuid4(), uuid4())

        assert raised.value.code == 404
        assert raised.value.description == "Document not found."

    def test_delete_uses_archived_guard_and_maps_it_to_403(
        self, documents: RecordingDocuments, request_context: RequestContext
    ) -> None:
        dataset_id, document_id = uuid4(), uuid4()
        documents.errors["delete_unarchived_document"] = DocumentArchivedError()

        with pytest.raises(ArchivedDocumentImmutableError) as raised:
            DocumentApi().delete(request_context, dataset_id, document_id)

        assert raised.value.code == 403
        assert raised.value.error_code == "archived_document_immutable"
        assert documents.calls == [
            (
                "delete_unarchived_document",
                request_context,
                {"dataset_id": str(dataset_id), "document_id": str(document_id)},
            )
        ]

    def test_download_delegates_and_serializes_url(
        self, documents: RecordingDocuments, request_context: RequestContext
    ) -> None:
        dataset_id, document_id = uuid4(), uuid4()
        documents.responses["get_download_url"] = "https://files.example/document"

        result = DocumentDownloadApi().get(request_context, dataset_id, document_id)

        assert result == {"url": "https://files.example/document"}
        assert documents.calls[-1] == (
            "get_download_url",
            request_context,
            {"dataset_id": str(dataset_id), "document_id": str(document_id)},
        )


class TestDocumentAdmissionPolicies:
    def test_create_by_text_declares_rate_and_billing_checks(self) -> None:
        policy = DocumentAddByTextApi.post.__dataset_admission_policy__  # pyrefly: ignore[missing-attribute]

        assert policy.rate_limit is True
        assert policy.billing_resources == ("vector_space", "documents")

    def test_delete_declares_rate_limit(self) -> None:
        policy = DocumentApi.delete.__dataset_admission_policy__  # pyrefly: ignore[missing-attribute]

        assert policy.rate_limit is True
        assert policy.billing_resources == ()


class TestDocumentRouteDeprecation:
    def test_create_by_text_legacy_alias_is_deprecated(self) -> None:
        deprecated_doc = DeprecatedDocumentAddByTextApi.post.__apidoc__  # pyrefly: ignore[missing-attribute]
        current_doc = DocumentAddByTextApi.post.__apidoc__  # pyrefly: ignore[missing-attribute]
        assert deprecated_doc["deprecated"] is True
        assert current_doc.get("deprecated") is not True

    def test_update_by_text_legacy_alias_is_deprecated(self) -> None:
        deprecated_doc = DeprecatedDocumentUpdateByTextApi.post.__apidoc__  # pyrefly: ignore[missing-attribute]
        current_doc = DocumentUpdateByTextApi.post.__apidoc__  # pyrefly: ignore[missing-attribute]
        assert deprecated_doc["deprecated"] is True
        assert current_doc.get("deprecated") is not True

    def test_update_by_file_legacy_aliases_are_deprecated(self) -> None:
        deprecated_doc = DeprecatedDocumentUpdateByFileApi.post.__apidoc__  # pyrefly: ignore[missing-attribute]
        current_doc = DocumentApi.patch.__apidoc__  # pyrefly: ignore[missing-attribute]
        assert deprecated_doc["deprecated"] is True
        assert current_doc.get("deprecated") is not True


@pytest.mark.parametrize("legacy_alias", [False, True])
@pytest.mark.parametrize("replace_content", [False, True])
def test_file_update_routes_preserve_attributes(
    legacy_alias: bool,
    replace_content: bool,
    app: Flask,
    request_context: RequestContext,
    documents: RecordingDocuments,
) -> None:
    dataset_id, document_id = uuid4(), uuid4()
    documents.responses["update_by_file"] = {"documents": [_document(str(document_id))], "batch": "batch"}
    data = {"data": json.dumps({"doc_language": "French"})}
    body = {**data, "file": (io.BytesIO(b"updated"), "guide.txt")} if replace_content else data
    handler = DeprecatedDocumentUpdateByFileApi().post if legacy_alias else DocumentApi().patch
    with app.test_request_context(method="POST" if legacy_alias else "PATCH", data=body):
        response, status = handler(request_context, dataset_id, document_id)
    assert status == 200
    assert response["document"]["id"] == str(document_id)
    assert documents.calls == [
        (
            "update_by_file",
            request_context,
            {
                "dataset_id": str(dataset_id),
                "document_id": str(document_id),
                "filename": "guide.txt" if replace_content else None,
                "content": b"updated" if replace_content else None,
                "mimetype": "text/plain" if replace_content else None,
                "settings": {"doc_language": "French"},
                "attribute_to_dataset_creator": True,
            },
        )
    ]


def test_legacy_text_creation_translates_permission_and_preserves_batch(
    app: Flask, request_context: RequestContext, documents: RecordingDocuments
) -> None:
    dataset_id = uuid4()
    documents.responses["create_by_text"] = {"documents": [_document()], "batch": "batch"}
    with app.test_request_context(json={"name": "Guide", "text": "body"}):
        result, status = DeprecatedDocumentAddByTextApi().post(request_context, dataset_id)
        assert status == 200
        assert result["batch"] == "batch"
        documents.errors["create_by_text"] = DatasetAccessDeniedError("cannot create")
        with pytest.raises(document_module.ForbiddenError, match="cannot create"):
            DeprecatedDocumentAddByTextApi().post(request_context, dataset_id)


def test_download_stream_retains_archive_until_response_closes(
    tmp_path: Path, app: Flask, request_context: RequestContext, documents: RecordingDocuments
) -> None:
    dataset_id, document_id = uuid4(), uuid4()
    archive = tmp_path / "selection.zip"
    archive.write_bytes(b"PK\x03\x04payload")
    documents.responses["build_download_zip"] = DocumentZip(str(archive), "selection.zip")
    with app.test_request_context(json={"document_ids": [str(document_id)]}):
        response = DocumentBatchDownloadZipApi().post(request_context, dataset_id)
        assert response.mimetype == "application/zip"
        assert "selection.zip" in response.headers["Content-Disposition"]
        assert archive.exists()
        chunks = [chunk if isinstance(chunk, bytes) else chunk.encode() for chunk in response.response]
        assert b"".join(chunks) == b"PK\x03\x04payload"
        response.close()
        assert not archive.exists()
    assert documents.calls == [
        ("build_download_zip", request_context, {"dataset_id": str(dataset_id), "document_ids": [str(document_id)]})
    ]


def test_batch_status_preserves_empty_results_and_maps_a_missing_dataset(
    app: Flask, request_context: RequestContext, documents: RecordingDocuments
) -> None:
    dataset_id = uuid4()
    empty_batch: list[object] = []
    documents.responses["get_batch_indexing_status"] = {"data": empty_batch}
    with app.test_request_context():
        assert DocumentIndexingStatusApi().get(request_context, dataset_id, "batch") == {"data": []}
        documents.errors["get_batch_indexing_status"] = DatasetNotFoundError()
        with pytest.raises(NotFoundError, match="Dataset not found"):
            DocumentIndexingStatusApi().get(request_context, dataset_id, "batch")
    assert documents.calls[0] == (
        "get_batch_indexing_status",
        request_context,
        {"dataset_id": str(dataset_id), "batch": "batch"},
    )


def test_document_file_and_metadata_inputs_are_validated_before_service_calls(
    app: Flask, request_context: RequestContext, documents: RecordingDocuments
) -> None:
    dataset_id, document_id = uuid4(), uuid4()
    with app.test_request_context(data={"data": "[]"}), pytest.raises(ValueError, match="JSON object"):
        DocumentApi().patch(request_context, dataset_id, document_id)
    with (
        app.test_request_context(data={"file": (io.BytesIO(b"value"), "")}),
        pytest.raises(document_module.FilenameNotExistsError),
    ):
        DocumentApi().patch(request_context, dataset_id, document_id)
    with (
        app.test_request_context(data={"file": (io.BytesIO(b"a"), "a.txt"), "second": (io.BytesIO(b"b"), "b.txt")}),
        pytest.raises(document_module.TooManyFilesError),
    ):
        DocumentApi().patch(request_context, dataset_id, document_id)
    with app.test_request_context("/?metadata=bad"), pytest.raises(document_module.InvalidMetadataError):
        DocumentApi().get(request_context, dataset_id, document_id)
    assert not documents.calls
