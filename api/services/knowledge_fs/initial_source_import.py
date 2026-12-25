"""Initial Source import operations shared by Space creation tasks and dataset upgrades."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from enums.knowledge_fs import KnowledgeFSControlSpaceState
from services.data_source.credential_gateway import VisibleDatasourceCredentials
from services.entities.account_entities import AccountSnapshot
from services.knowledge_fs.data_facade import KnowledgeFSDataFacade
from services.knowledge_fs.product_dto import (
    KnowledgeFSCrawlImportPayload,
    KnowledgeFSDeferredSyncPolicyPayload,
    KnowledgeFSInitialOnlineDocumentSourcePayload,
    KnowledgeFSInitialSourcePayload,
    KnowledgeFSInitialWebsiteSourcePayload,
    KnowledgeFSNamespacePreviewConsumePayload,
    KnowledgeFSOnlineDocumentWorkflowImportPayload,
    KnowledgeFSOnlineDriveWorkflowImportPayload,
    KnowledgeFSSourceConnectionCreatePayload,
    KnowledgeFSSourceCreatePayload,
    KnowledgeFSSourceResponse,
    KnowledgeFSSourceSyncPolicyPayload,
    KnowledgeFSSourceUpdatePayload,
    KnowledgeFSSourceWorkflowImportPayload,
    knowledge_fs_initial_preview_configuration_fingerprint,
)
from services.knowledge_fs.product_remote import (
    KnowledgeFSProductRequestRejectedError,
    KnowledgeFSProductResourceNotFoundError,
)
from services.knowledge_fs.spaces.contracts import KnowledgeFSInitialSourceSubmission
from services.knowledge_fs.spaces.errors import KnowledgeFSInitialSourceError, KnowledgeFSInitialSourceNotReadyError

_LEGACY_WEBSITE_PLUGIN_IDS = {
    "firecrawl": "langgenius/firecrawl_datasource",
    "jinareader": "langgenius/jina_datasource",
    "watercrawl": "watercrawl/watercrawl_datasource",
}
_PAGE_SIZE = 200

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _DatasourceBinding:
    credential_id: str | None
    datasource: str
    plugin_id: str
    provider: str
    provider_id: str
    provider_kind: str


def _binding(payload: KnowledgeFSInitialSourcePayload) -> _DatasourceBinding:
    if isinstance(payload, KnowledgeFSInitialWebsiteSourcePayload):
        normalized_provider = "".join(character for character in payload.provider.lower() if character.isalnum())
        plugin_id = payload.plugin_id or _LEGACY_WEBSITE_PLUGIN_IDS.get(normalized_provider)
        if plugin_id is None:
            raise KnowledgeFSInitialSourceError("Website datasource plugin binding is required")
        return _DatasourceBinding(
            credential_id=payload.credential_id,
            datasource=payload.datasource,
            plugin_id=plugin_id,
            provider=payload.provider,
            provider_id="plugin-daemon-website",
            provider_kind="website",
        )
    if isinstance(payload, KnowledgeFSInitialOnlineDocumentSourcePayload):
        return _DatasourceBinding(
            credential_id=payload.credential_id,
            datasource=payload.datasource,
            plugin_id=payload.plugin_id,
            provider=payload.provider,
            provider_id="plugin-daemon-online-document",
            provider_kind="online-document",
        )
    return _DatasourceBinding(
        credential_id=payload.credential_id,
        datasource=payload.datasource,
        plugin_id=payload.plugin_id,
        provider=payload.provider,
        provider_id="plugin-daemon-online-drive",
        provider_kind="online-drive",
    )


def _request_id(*, operation_id: str, payload: KnowledgeFSInitialSourcePayload) -> str:
    # Preserve the original website request ID so retries from the previous rollout
    # reconcile with the same provisional Source.
    if isinstance(payload, KnowledgeFSInitialWebsiteSourcePayload):
        return f"initial-website-source:{operation_id}"
    return f"initial-source:{operation_id}"


def _find_initial_source(*, facade, tenant_id: str, account_id: str, control_space_id: str, request_id: str):
    cursor: str | None = None
    while True:
        response = facade.list_sources(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            cursor=cursor,
            limit=_PAGE_SIZE,
        )
        for source in response.data:
            if source.metadata.get("clientRequestId") == request_id:
                return source
        if not response.next_cursor:
            return None
        cursor = response.next_cursor


def _find_credential(
    *, credentials: VisibleDatasourceCredentials, tenant_id: str, account_id: str, binding: _DatasourceBinding
) -> tuple[str, str]:
    credential = credentials.get_visible_preferred(
        workspace_id=tenant_id,
        actor_id=account_id,
        provider=binding.provider,
        plugin_id=binding.plugin_id,
        credential_id=binding.credential_id,
    )
    if credential is None:
        raise KnowledgeFSInitialSourceError("Datasource credential is unavailable")
    return credential.id, credential.name or binding.provider


def _find_or_create_connection(
    *,
    facade,
    tenant_id: str,
    account_id: str,
    control_space_id: str,
    binding: _DatasourceBinding,
    credential_id: str,
    credential_name: str,
):
    providers = facade.list_source_providers(
        tenant_id=tenant_id,
        account_id=account_id,
        control_space_id=control_space_id,
    )
    if not any(provider.id == binding.provider_id and provider.available for provider in providers.data):
        raise KnowledgeFSInitialSourceError(f"{binding.provider_kind} provider is unavailable")

    expected_configuration: dict[str, bool | int | str] = {
        "credentialId": credential_id,
        "datasource": binding.datasource,
        "pluginId": binding.plugin_id,
        "provider": binding.provider,
        "providerKind": binding.provider_kind,
    }
    cursor: str | None = None
    while True:
        response = facade.list_source_connections(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            cursor=cursor,
            limit=_PAGE_SIZE,
        )
        for connection in response.data:
            if connection.provider_id != binding.provider_id:
                continue
            if any(connection.configuration.get(key) != value for key, value in expected_configuration.items()):
                continue
            if connection.status == "active":
                return connection
            if connection.status == "provisioning":
                raise KnowledgeFSInitialSourceNotReadyError("Datasource connection is still provisioning")
            raise KnowledgeFSInitialSourceError(f"Datasource connection is unavailable in state {connection.status}")
        if not response.next_cursor:
            break
        cursor = response.next_cursor

    connection = facade.create_source_connection(
        tenant_id=tenant_id,
        account_id=account_id,
        control_space_id=control_space_id,
        payload=KnowledgeFSSourceConnectionCreatePayload(
            authKind="endpoint",
            configuration=expected_configuration,
            credentials={},
            name=credential_name,
            providerId=binding.provider_id,
        ),
    )
    if connection.status != "active":
        raise KnowledgeFSInitialSourceNotReadyError("Datasource connection is still provisioning")
    return connection


def _source_payload(
    *,
    payload: KnowledgeFSInitialSourcePayload,
    binding: _DatasourceBinding,
    credential_id: str,
    connection_id: str,
    request_id: str,
) -> KnowledgeFSSourceCreatePayload:
    metadata: dict[str, object] = {
        "clientRequestId": request_id,
        "preview": True,
        "providerId": binding.provider_id,
        "providerKind": binding.provider_kind,
        "providerName": payload.provider_display_name or payload.provider,
    }
    if "parameters" in payload.model_fields_set:
        metadata["datasourceParameterMode"] = "exact"
        metadata["parameters"] = dict(payload.parameters)
    if isinstance(payload, KnowledgeFSInitialWebsiteSourcePayload):
        metadata.update(
            {
                "credentialId": credential_id,
                "datasource": binding.datasource,
                "pluginId": binding.plugin_id,
                "provider": binding.provider,
            }
        )
        metadata["crawlOptions"] = {
            "includeSubpages": payload.crawl_options.include_subpages,
            "limit": payload.crawl_options.limit,
        }
        metadata["initialPreview"] = {
            "configurationFingerprint": knowledge_fs_initial_preview_configuration_fingerprint(payload),
            "requestedSourceUrls": [selection.source_url for selection in payload.selection],
            "canonicalSourceUrls": [selection.canonical_url for selection in payload.selection],
        }
        source_type: Literal["connector", "web"] = "web"
        uri = payload.root_url
    else:
        source_type = "connector"
        uri = f"connector://{connection_id}"
    return KnowledgeFSSourceCreatePayload(
        connectionId=connection_id,
        metadata=metadata,
        name=payload.name,
        status="disabled",
        type=source_type,
        uri=uri,
    )


def _start_workflow(
    *,
    facade,
    tenant_id: str,
    account_id: str,
    control_space_id: str,
    source_id: str,
    request_id: str,
    payload: KnowledgeFSInitialSourcePayload,
):
    if isinstance(payload, KnowledgeFSInitialWebsiteSourcePayload):
        if payload.preview_job_id:
            if not payload.preview_configuration_fingerprint or any(
                not selection.page_id for selection in payload.selection
            ):
                raise ValueError("Website namespace preview selection requires page IDs and fingerprint")
            page_ids = [selection.page_id for selection in payload.selection if selection.page_id is not None]
            imported = facade.consume_namespace_source_preview(
                tenant_id=tenant_id,
                account_id=account_id,
                control_space_id=control_space_id,
                source_id=source_id,
                payload=KnowledgeFSNamespacePreviewConsumePayload(
                    previewJobId=payload.preview_job_id,
                    pageIds=page_ids,
                    configurationFingerprint=payload.preview_configuration_fingerprint,
                ),
                idempotency_key=f"{request_id}:crawl-import",
            )
            return facade.get_source_workflow(
                tenant_id=tenant_id,
                account_id=account_id,
                control_space_id=control_space_id,
                run_id=imported.workflow_id,
            )
        workflow = facade.import_selected_source_crawl(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            source_id=source_id,
            payload=KnowledgeFSCrawlImportPayload(
                sourceUrls=[selection.source_url for selection in payload.selection],
            ),
            idempotency_key=f"{request_id}:crawl-import",
        )
        return workflow
    if isinstance(payload, KnowledgeFSInitialOnlineDocumentSourcePayload):
        import_payload = KnowledgeFSSourceWorkflowImportPayload(
            KnowledgeFSOnlineDocumentWorkflowImportPayload(
                kind="online-document-import",
                items=payload.selection,
            )
        )
    else:
        import_payload = KnowledgeFSSourceWorkflowImportPayload(
            KnowledgeFSOnlineDriveWorkflowImportPayload(
                kind="online-drive-import",
                items=payload.selection,
            )
        )
    return facade.import_source_workflow(
        tenant_id=tenant_id,
        account_id=account_id,
        control_space_id=control_space_id,
        source_id=source_id,
        payload=import_payload,
        idempotency_key=f"{request_id}:connector-import",
    )


def _sync_policy_payload(
    *, payload: KnowledgeFSInitialSourcePayload, expected_revision: int, source_version: int
) -> KnowledgeFSSourceSyncPolicyPayload:
    if payload.sync_policy == "manual":
        return KnowledgeFSSourceSyncPolicyPayload(
            enabled=False,
            mode="manual",
            expectedRevision=expected_revision,
            expectedSourceVersion=source_version,
        )
    if payload.sync_policy == "daily":
        return KnowledgeFSSourceSyncPolicyPayload(
            enabled=True,
            mode="interval",
            expectedRevision=expected_revision,
            expectedSourceVersion=source_version,
        )
    if payload.sync_policy == "custom":
        return KnowledgeFSSourceSyncPolicyPayload(
            customIntervalSeconds=payload.custom_interval_seconds,
            enabled=True,
            mode="custom",
            expectedRevision=expected_revision,
            expectedSourceVersion=source_version,
        )
    raise ValueError(f"Unsupported sync policy: {payload.sync_policy}")


def _deferred_sync_policy_payload(payload: KnowledgeFSInitialSourcePayload) -> dict[str, object]:
    if payload.sync_policy == "manual":
        policy = KnowledgeFSDeferredSyncPolicyPayload(enabled=False, mode="manual")
    elif payload.sync_policy == "daily":
        policy = KnowledgeFSDeferredSyncPolicyPayload(enabled=True, mode="interval")
    elif payload.sync_policy == "custom":
        policy = KnowledgeFSDeferredSyncPolicyPayload(
            customIntervalSeconds=payload.custom_interval_seconds,
            enabled=True,
            mode="custom",
        )
    else:
        raise ValueError(f"Unsupported sync policy: {payload.sync_policy}")
    return policy.model_dump(mode="json", by_alias=True)


@dataclass(frozen=True, slots=True)
class InitialSourceImportService:
    load_facade: Callable[[], KnowledgeFSDataFacade]
    credentials: VisibleDatasourceCredentials
    account: Callable[[str], AccountSnapshot | None]
    space: Callable[[str, str], tuple[KnowledgeFSControlSpaceState, bool] | None]

    def _facade(self, tenant_id: str, control_space_id: str) -> KnowledgeFSDataFacade:
        target = self.space(tenant_id, control_space_id)
        if target is None:
            raise KnowledgeFSInitialSourceError("KnowledgeFS control-space was not found")
        state, bound = target
        if state is KnowledgeFSControlSpaceState.PROVISIONING:
            raise KnowledgeFSInitialSourceNotReadyError("KnowledgeFS Space is still provisioning")
        if state is not KnowledgeFSControlSpaceState.ACTIVE or not bound:
            raise KnowledgeFSInitialSourceError(
                f"KnowledgeFS Space cannot accept an initial Source in state {state.value}"
            )
        return self.load_facade()

    def _find_or_create_source(
        self,
        facade: KnowledgeFSDataFacade,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        request_id: str,
        payload: KnowledgeFSInitialSourcePayload,
    ) -> KnowledgeFSSourceResponse:
        source = _find_initial_source(
            facade=facade,
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            request_id=request_id,
        )
        if source is None:
            binding = _binding(payload)
            if self.account(account_id) is None:
                raise KnowledgeFSInitialSourceError("Initial Source account was not found")
            credential_id, credential_name = _find_credential(
                credentials=self.credentials,
                tenant_id=tenant_id,
                account_id=account_id,
                binding=binding,
            )
            connection = _find_or_create_connection(
                facade=facade,
                tenant_id=tenant_id,
                account_id=account_id,
                control_space_id=control_space_id,
                binding=binding,
                credential_id=credential_id,
                credential_name=credential_name,
            )
            source = facade.create_source(
                tenant_id=tenant_id,
                account_id=account_id,
                control_space_id=control_space_id,
                payload=_source_payload(
                    payload=payload,
                    binding=binding,
                    credential_id=credential_id,
                    connection_id=connection.id,
                    request_id=request_id,
                ),
            )
        return source

    def start(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        operation_id: str,
        payload: KnowledgeFSInitialSourcePayload,
        workflow_id: str | None = None,
    ) -> str:
        """Idempotently create a provisional Source, import its selection, and commit it."""

        facade = self._facade(tenant_id, control_space_id)
        if workflow_id is not None:
            workflow = facade.get_source_workflow(
                tenant_id=tenant_id,
                account_id=account_id,
                control_space_id=control_space_id,
                run_id=workflow_id,
            )
            if workflow.source_id is None:
                raise KnowledgeFSInitialSourceError("Initial Source import workflow has no Source")
            source_id = workflow.source_id
        else:
            request_id = _request_id(operation_id=operation_id, payload=payload)
            source = self._find_or_create_source(facade, tenant_id, account_id, control_space_id, request_id, payload)
            source_id = source.id
            try:
                workflow = _start_workflow(
                    facade=facade,
                    tenant_id=tenant_id,
                    account_id=account_id,
                    control_space_id=control_space_id,
                    source_id=source_id,
                    request_id=request_id,
                    payload=payload,
                )
            except KnowledgeFSProductRequestRejectedError as exc:
                if not isinstance(payload, KnowledgeFSInitialWebsiteSourcePayload) or exc.status_code == 429:
                    raise
                failed_source = facade.get_source(
                    tenant_id=tenant_id,
                    account_id=account_id,
                    control_space_id=control_space_id,
                    source_id=source_id,
                )
                failure = exc.failure
                facade.update_source(
                    tenant_id=tenant_id,
                    account_id=account_id,
                    control_space_id=control_space_id,
                    source_id=source_id,
                    payload=KnowledgeFSSourceUpdatePayload(
                        expectedVersion=failed_source.version,
                        metadata={
                            "initialImport": {
                                "canonicalSourceUrls": [selection.canonical_url for selection in payload.selection],
                                "configurationFingerprint": knowledge_fs_initial_preview_configuration_fingerprint(
                                    payload
                                ),
                                "errorCode": failure.code if failure is not None else "SOURCE_WORKFLOW_FAILED",
                                "errorMessage": failure.message if failure is not None else str(exc),
                                "requestedSourceUrls": [selection.source_url for selection in payload.selection],
                                "state": "failed",
                                "syncPolicy": _deferred_sync_policy_payload(payload),
                            },
                            "preview": False,
                        },
                        status="disabled",
                    ),
                )
                raise

        if workflow.state in {"queued", "running", "crawling", "importing", "syncing"}:
            raise KnowledgeFSInitialSourceNotReadyError(
                "Initial Source import is still running",
                workflow_id=workflow.id,
            )
        if workflow.state != "completed":
            failed_source = facade.get_source(
                tenant_id=tenant_id,
                account_id=account_id,
                control_space_id=control_space_id,
                source_id=source_id,
            )
            error_message = workflow.failure.message if workflow.failure is not None else None
            initial_import: dict[str, object] = {
                "errorCode": workflow.last_error_code,
                "errorMessage": error_message,
                "state": workflow.state,
                "workflowId": workflow.id,
            }
            if isinstance(payload, KnowledgeFSInitialWebsiteSourcePayload):
                initial_import.update(
                    {
                        "configurationFingerprint": knowledge_fs_initial_preview_configuration_fingerprint(payload),
                        "requestedSourceUrls": [selection.source_url for selection in payload.selection],
                        "canonicalSourceUrls": [selection.canonical_url for selection in payload.selection],
                        "syncPolicy": _deferred_sync_policy_payload(payload),
                    }
                )
            if (
                failed_source.metadata.get("preview") is not False
                or failed_source.metadata.get("initialImport") != initial_import
                or failed_source.status != "disabled"
            ):
                facade.update_source(
                    tenant_id=tenant_id,
                    account_id=account_id,
                    control_space_id=control_space_id,
                    source_id=source_id,
                    payload=KnowledgeFSSourceUpdatePayload(
                        expectedVersion=failed_source.version,
                        metadata={
                            "initialImport": initial_import,
                            "preview": False,
                        },
                        status="disabled",
                    ),
                )
            logger.error(
                "Initial Source import failed",
                extra={
                    "control_space_id": control_space_id,
                    "error_code": workflow.last_error_code,
                    "error_message": error_message,
                    "source_id": source_id,
                    "workflow_id": workflow.id,
                    "workflow_state": workflow.state,
                },
            )
            return workflow.id

        imported_source = facade.get_source(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            source_id=source_id,
        )
        if imported_source.status == "active" and imported_source.metadata.get("preview") is False:
            committed_source = imported_source
        else:
            committed_source = facade.update_source(
                tenant_id=tenant_id,
                account_id=account_id,
                control_space_id=control_space_id,
                source_id=source_id,
                payload=KnowledgeFSSourceUpdatePayload(
                    expectedVersion=imported_source.version,
                    metadata={"preview": False},
                    status="active",
                ),
            )
        try:
            current_policy = facade.get_source_sync_policy(
                tenant_id=tenant_id,
                account_id=account_id,
                control_space_id=control_space_id,
                source_id=source_id,
            )
            expected_revision = current_policy.revision
        except KnowledgeFSProductResourceNotFoundError:
            expected_revision = 0
        facade.update_source_sync_policy(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            source_id=source_id,
            payload=_sync_policy_payload(
                payload=payload,
                expected_revision=expected_revision,
                source_version=committed_source.version,
            ),
        )
        return workflow.id

    def submit_for_upgrade(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        operation_id: str,
        payload: KnowledgeFSInitialSourcePayload,
        existing_source_id: str | None,
        existing_connection_id: str | None,
    ) -> KnowledgeFSInitialSourceSubmission:
        """Retry only the import once the source exists."""
        facade = self._facade(tenant_id, control_space_id)
        request_id = _request_id(operation_id=operation_id, payload=payload)
        if existing_source_id is None:
            source = self._find_or_create_source(facade, tenant_id, account_id, control_space_id, request_id, payload)
            if source.connection_id is None:
                raise KnowledgeFSInitialSourceError("Initial Source has no connection")

            if source.status != "active" or source.metadata.get("preview") is not False:
                source = facade.update_source(
                    tenant_id=tenant_id,
                    account_id=account_id,
                    control_space_id=control_space_id,
                    source_id=source.id,
                    payload=KnowledgeFSSourceUpdatePayload(
                        expectedVersion=source.version,
                        metadata={"preview": False, "upgradeJobId": operation_id},
                        status="active",
                    ),
                )

            try:
                current_policy = facade.get_source_sync_policy(
                    tenant_id=tenant_id,
                    account_id=account_id,
                    control_space_id=control_space_id,
                    source_id=source.id,
                )
                expected_revision = current_policy.revision
            except KnowledgeFSProductResourceNotFoundError:
                expected_revision = 0
            facade.update_source_sync_policy(
                tenant_id=tenant_id,
                account_id=account_id,
                control_space_id=control_space_id,
                source_id=source.id,
                payload=_sync_policy_payload(
                    payload=payload,
                    expected_revision=expected_revision,
                    source_version=source.version,
                ),
            )

            source_id = source.id
            connection_id = source.connection_id or ""
        else:
            source_id = existing_source_id
            connection_id = existing_connection_id or ""

        workflow_id: str | None = None
        workflow_error: str | None = None
        try:
            workflow = _start_workflow(
                facade=facade,
                tenant_id=tenant_id,
                account_id=account_id,
                control_space_id=control_space_id,
                source_id=source_id,
                request_id=request_id,
                payload=payload,
            )
            workflow_id = workflow.id
        except Exception as exc:
            workflow_error = type(exc).__name__
            logger.warning(
                "KnowledgeFS upgrade Source was created but its first import was not submitted",
                extra={
                    "control_space_id": control_space_id,
                    "error_code": workflow_error,
                    "source_id": source_id,
                },
            )
        return KnowledgeFSInitialSourceSubmission(
            connection_id=connection_id,
            source_id=source_id,
            workflow_id=workflow_id,
            workflow_error=workflow_error,
        )
