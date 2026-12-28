"""Datasource previews through the datasource plugins, and website preview jobs on KnowledgeFS."""

from collections.abc import Callable, Generator
from contextlib import contextmanager
from typing import Protocol

from pydantic import JsonValue, TypeAdapter, ValidationError

from services.knowledge_fs.errors import KnowledgeFSAccessDeniedError, KnowledgeFSRemoteReplyInvalidError
from services.knowledge_fs.product_dto import (
    KnowledgeFSInitialSourcePreviewPayload,
    KnowledgeFSInitialSourcePreviewResponse,
    KnowledgeFSInitialWebsiteSourcePreviewPayload,
    KnowledgeFSNamespacePreviewJobResponse,
    knowledge_fs_initial_preview_configuration_fingerprint,
)
from services.knowledge_fs.product_remote import KnowledgeFSProductResourceNotFoundError
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.source_previews.contracts import (
    DatasourceSelection,
    KnowledgeFSNamespacePreviewState,
    KnowledgeFSSourcePreviewKind,
    PreviewJob,
    PreviewPage,
    SourcePreview,
)
from services.knowledge_fs.source_previews.errors import PreviewJobNotFoundError, PreviewRejectedError
from services.knowledge_fs.space_access.contracts import SpaceGrant

_SOURCE_PREVIEW = TypeAdapter(SourcePreview)

type _PreviewPayload = KnowledgeFSInitialSourcePreviewPayload | KnowledgeFSInitialWebsiteSourcePreviewPayload


class _PreviewEngine(Protocol):
    def require_visible_credential(self, *, tenant_id: str, account_id: str, payload: _PreviewPayload) -> None: ...

    def preview(
        self, *, tenant_id: str, account_id: str, payload: _PreviewPayload
    ) -> KnowledgeFSInitialSourcePreviewResponse: ...


class PluginDatasourcePreviews:
    def __init__(self, *, load_engine: Callable[[], _PreviewEngine]) -> None:
        self._load_engine = load_engine

    def require_visible_credential(self, *, workspace_id: str, account_id: str, selection: DatasourceSelection) -> None:
        with _preview_errors():
            self._load_engine().require_visible_credential(
                tenant_id=workspace_id, account_id=account_id, payload=_payload(selection)
            )

    def preview(self, *, workspace_id: str, account_id: str, selection: DatasourceSelection) -> SourcePreview:
        with _preview_errors():
            result = self._load_engine().preview(
                tenant_id=workspace_id, account_id=account_id, payload=_payload(selection)
            )
            return _SOURCE_PREVIEW.validate_python(result.model_dump())


class RemotePreviewJobsGateway:
    def __init__(self, *, remote: KnowledgeFSRemoteCalls) -> None:
        self._remote = remote

    def create(self, *, grant: SpaceGrant, selection: DatasourceSelection, root_url: str) -> str:
        payload = KnowledgeFSInitialWebsiteSourcePreviewPayload.model_validate(_fields(selection))
        reply = self._remote.json(
            grant=grant,
            payload={
                "credentialId": payload.credential_id,
                "datasource": payload.datasource,
                "pluginId": payload.plugin_id,
                "provider": payload.provider,
                "parameters": _json_object(payload.parameters),
                "rootUrl": root_url,
                "configurationFingerprint": knowledge_fs_initial_preview_configuration_fingerprint(payload),
            },
        )
        return _job(reply).job_id

    def get(self, *, grant: SpaceGrant, job_id: str) -> PreviewJob:
        with _job_lookup():
            reply = self._remote.json(grant=grant, path_parameters=(("jobId", job_id),))
        return _job(reply)

    def cancel(self, *, grant: SpaceGrant, job_id: str) -> PreviewJob:
        with _job_lookup():
            reply = self._remote.json(grant=grant, path_parameters=(("jobId", job_id),))
        return _job(reply)


def _payload(selection: DatasourceSelection) -> _PreviewPayload:
    """The selection as the preview engine takes it; the one place it is converted."""
    if selection.kind is KnowledgeFSSourcePreviewKind.WEBSITE_CRAWL:
        return KnowledgeFSInitialWebsiteSourcePreviewPayload.model_validate(_fields(selection))
    return KnowledgeFSInitialSourcePreviewPayload.model_validate(_fields(selection))


def _fields(selection: DatasourceSelection) -> dict[str, object]:
    return {
        "kind": selection.kind.value,
        "credential_id": selection.credential_id,
        "datasource": selection.datasource,
        "plugin_id": selection.plugin_id,
        "provider": selection.provider,
        "provider_display_name": selection.provider_display_name,
        "parameters": dict(selection.parameters),
    }


_JSON_VALUE_ADAPTER: TypeAdapter[JsonValue] = TypeAdapter(JsonValue)


def _json_object(parameters: object) -> JsonValue:
    return _JSON_VALUE_ADAPTER.validate_python(parameters)


def _job(reply: JsonValue) -> PreviewJob:
    try:
        job = KnowledgeFSNamespacePreviewJobResponse.model_validate(reply)
    except ValidationError as error:
        raise KnowledgeFSRemoteReplyInvalidError("KnowledgeFS returned an invalid preview job") from error
    return PreviewJob(
        job_id=job.job_id,
        state=KnowledgeFSNamespacePreviewState(job.status),
        configuration_fingerprint=job.configuration_fingerprint,
        pages=tuple(
            PreviewPage(
                source_url=page.source_url, page_id=page.page_id, title=page.title, description=page.description
            )
            for page in job.pages
        ),
    )


@contextmanager
def _job_lookup() -> Generator[None]:
    try:
        yield
    except KnowledgeFSProductResourceNotFoundError as error:
        raise PreviewJobNotFoundError("Datasource preview job was not found") from error


@contextmanager
def _preview_errors() -> Generator[None]:
    """A credential the member may not use is a denial; a datasource answer that does not fit is a rejection."""
    try:
        yield
    except PermissionError as error:
        raise KnowledgeFSAccessDeniedError(str(error)) from error
    except ValidationError as error:
        raise PreviewRejectedError(str(error)) from error
