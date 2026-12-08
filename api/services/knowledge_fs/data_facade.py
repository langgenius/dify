"""Typed KnowledgeFS BFF facade over operation capabilities and internal transports."""

from __future__ import annotations

from collections.abc import Callable

from pydantic import BaseModel, JsonValue, TypeAdapter, ValidationError

from services.knowledge_fs.capability_broker import (
    KnowledgeFSProductCapabilityIssuer,
)
from services.knowledge_fs.product_dto import (
    KnowledgeFSAdmittedQueryRequest,
    KnowledgeFSCatQuery,
    KnowledgeFSCatResponse,
    KnowledgeFSCrawlImportPayload,
    KnowledgeFSDiffQuery,
    KnowledgeFSDiffResponse,
    KnowledgeFSEmbeddingSettingsResponse,
    KnowledgeFSFindQuery,
    KnowledgeFSGrepQuery,
    KnowledgeFSGrepResponse,
    KnowledgeFSListQuery,
    KnowledgeFSListResponse,
    KnowledgeFSNamespacePreviewConsumePayload,
    KnowledgeFSNamespacePreviewCreatePayload,
    KnowledgeFSNamespacePreviewImportResponse,
    KnowledgeFSNamespacePreviewJobResponse,
    KnowledgeFSProfileMigrationResponse,
    KnowledgeFSResearchTaskCreatePayload,
    KnowledgeFSResearchTaskPlanPayload,
    KnowledgeFSRetrievalProfileUpdatePayload,
    KnowledgeFSRetrievalSettingsResponse,
    KnowledgeFSSettingsPayload,
    KnowledgeFSSettingsResponse,
    KnowledgeFSSettingsUpdateResponse,
    KnowledgeFSSourceConnectionCreatePayload,
    KnowledgeFSSourceConnectionListResponse,
    KnowledgeFSSourceConnectionResponse,
    KnowledgeFSSourceCreatePayload,
    KnowledgeFSSourceListResponse,
    KnowledgeFSSourceProviderListResponse,
    KnowledgeFSSourceResponse,
    KnowledgeFSSourceSyncPolicyPayload,
    KnowledgeFSSourceSyncPolicyResponse,
    KnowledgeFSSourceUpdatePayload,
    KnowledgeFSSourceWorkflowImportPayload,
    KnowledgeFSSourceWorkflowResponse,
    KnowledgeFSSpaceUpdatePayload,
    KnowledgeFSStatQuery,
    KnowledgeFSStatResponse,
    KnowledgeFSTreeQuery,
    KnowledgeFSTreeResponse,
)
from services.knowledge_fs.product_operations import KNOWLEDGE_FS_PRODUCT_OPERATIONS, is_product_operation_ready
from services.knowledge_fs.product_remote import (
    KnowledgeFSOperationUnavailableError,
    KnowledgeFSProductRemoteError,
    KnowledgeFSProductRemotePort,
    KnowledgeFSProductRequestRejectedError,
    KnowledgeFSRemoteJSONRequest,
    KnowledgeFSRemoteSSERequest,
    KnowledgeFSRemoteSSEResponse,
)
from services.knowledge_fs.remote_calls import resolve_product_path as _resolve_product_path
from services.knowledge_fs.retrieval_contracts import (
    KnowledgeFSRetrievalTestPayload,
    KnowledgeFSRetrievalTestResponse,
)
from services.knowledge_fs.service_api_authorization import KnowledgeFSServiceApiProfile
from services.knowledge_fs.service_query_image_upload import validate_service_query_image_references
from services.knowledge_fs.space_settings.change_rule import (
    DraftEdit,
    EmbeddingProfileReplacement,
    RetrievalProfileReplacement,
    plan_settings_change,
)
from services.knowledge_fs.space_settings.contracts import ActiveProfileRevisions, SpaceSettingsChange
from services.knowledge_fs.space_settings.errors import (
    SpaceSettingsChangeRejectedError,
    SpaceSettingsRetrievalProfileUnavailableError,
    SpaceSettingsRevisionConflictError,
)
from services.knowledge_fs.space_settings.public_failures import settings_revision_conflict_failure

_SETTINGS_CHANGE = TypeAdapter(SpaceSettingsChange)


class KnowledgeFSDataFacade:
    def __init__(
        self,
        *,
        broker: KnowledgeFSProductCapabilityIssuer,
        remote: KnowledgeFSProductRemotePort,
    ) -> None:
        self._broker = broker
        self._remote = remote

    def stream_query(
        self,
        *,
        capability_token: str,
        trace_id: str,
        payload: KnowledgeFSAdmittedQueryRequest,
    ) -> KnowledgeFSRemoteSSEResponse:
        operation_id = "createQuery"
        _assert_sse_bff_ready(operation_id)
        operation = KNOWLEDGE_FS_PRODUCT_OPERATIONS[operation_id]
        if operation.kfs_path is None:
            raise KnowledgeFSOperationUnavailableError("KnowledgeFS query stream path is unavailable")
        return self._remote.execute_sse(
            KnowledgeFSRemoteSSERequest(
                operation_id=operation_id,
                method=operation.method,
                path=operation.kfs_path,
                capability_token=capability_token,
                trace_id=trace_id,
                payload=payload.model_dump(mode="json", by_alias=True, exclude_none=True),
            )
        )

    def list_knowledge_fs(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        query: KnowledgeFSListQuery,
    ) -> KnowledgeFSListResponse:
        raw = self._interactive(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            operation_id="listKnowledgeFs",
            query=_knowledge_fs_query(
                ("path", query.path),
                ("limit", query.limit),
                ("cursor", query.cursor),
                ("consistencyClass", query.consistency_class),
            ),
        )
        return KnowledgeFSListResponse.model_validate(raw)

    def tree_knowledge_fs(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        query: KnowledgeFSTreeQuery,
    ) -> KnowledgeFSTreeResponse:
        raw = self._interactive(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            operation_id="treeKnowledgeFs",
            query=_knowledge_fs_query(
                ("path", query.path),
                ("limit", query.limit),
                ("cursor", query.cursor),
                ("depth", query.depth),
                ("consistencyClass", query.consistency_class),
            ),
        )
        return KnowledgeFSTreeResponse.model_validate(raw)

    def grep_knowledge_fs(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        query: KnowledgeFSGrepQuery,
    ) -> KnowledgeFSGrepResponse:
        raw = self._interactive(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            operation_id="grepKnowledgeFs",
            query=_knowledge_fs_query(
                ("path", query.path),
                ("limit", query.limit),
                ("cursor", query.cursor),
                ("q", query.query),
                ("timeoutMs", query.timeout_ms),
                ("consistencyClass", query.consistency_class),
            ),
        )
        return KnowledgeFSGrepResponse.model_validate(raw)

    def find_knowledge_fs(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        query: KnowledgeFSFindQuery,
    ) -> KnowledgeFSListResponse:
        raw = self._interactive(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            operation_id="findKnowledgeFs",
            query=_knowledge_fs_query(
                ("path", query.path),
                ("limit", query.limit),
                ("cursor", query.cursor),
                ("metadataKey", query.metadata_key),
                ("metadataValue", query.metadata_value),
                ("nameContains", query.name_contains),
                ("resourceType", query.resource_type),
                ("consistencyClass", query.consistency_class),
            ),
        )
        return KnowledgeFSListResponse.model_validate(raw)

    def diff_knowledge_fs(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        query: KnowledgeFSDiffQuery,
    ) -> KnowledgeFSDiffResponse:
        raw = self._interactive(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            operation_id="diffKnowledgeFs",
            query=_knowledge_fs_query(
                ("oldPath", query.old_path),
                ("newPath", query.new_path),
                ("mode", query.mode),
                ("semantic", query.semantic),
                ("consistencyClass", query.consistency_class),
            ),
        )
        return KnowledgeFSDiffResponse.model_validate(raw)

    def cat_knowledge_fs(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        query: KnowledgeFSCatQuery,
    ) -> KnowledgeFSCatResponse:
        raw = self._interactive(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            operation_id="catKnowledgeFs",
            query=_knowledge_fs_query(
                ("path", query.path),
                ("limit", query.limit),
                ("cursor", query.cursor),
                ("consistencyClass", query.consistency_class),
            ),
        )
        return KnowledgeFSCatResponse.model_validate(raw)

    def stat_knowledge_fs(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        query: KnowledgeFSStatQuery,
    ) -> KnowledgeFSStatResponse:
        raw = self._interactive(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            operation_id="statKnowledgeFs",
            query=_knowledge_fs_query(
                ("path", query.path),
                ("consistencyClass", query.consistency_class),
            ),
        )
        return KnowledgeFSStatResponse.model_validate(raw)

    def retrieve_evidence(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        payload: KnowledgeFSRetrievalTestPayload,
    ) -> KnowledgeFSRetrievalTestResponse:
        """Hybrid retrieval as the member (no answer generation), for personal agents."""
        return KnowledgeFSRetrievalTestResponse.model_validate(
            self._interactive(
                tenant_id=tenant_id,
                account_id=account_id,
                control_space_id=control_space_id,
                operation_id="retrieveEvidence",
                payload=payload,
            )
        )

    def open_knowledge_fs_node(
        self, *, tenant_id: str, account_id: str, control_space_id: str, node_id: str
    ) -> JsonValue:
        """One citation-ready passage with its source location."""
        return self._interactive(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            operation_id="openNodeKnowledgeFs",
            query=(("nodeId", node_id),),
        )

    def update_space(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        payload: KnowledgeFSSpaceUpdatePayload,
    ) -> JsonValue:
        return self._interactive(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            operation_id="updateSpace",
            payload=payload,
        )

    def update_service_settings(
        self, *, profile: KnowledgeFSServiceApiProfile, payload: KnowledgeFSSettingsPayload
    ) -> KnowledgeFSSettingsUpdateResponse:
        """Reuse profile migration orchestration with the authenticated service principal."""

        def execute(operation_id: str, body: BaseModel | None) -> JsonValue:
            return self.execute_service(profile=profile, operation_id=operation_id, payload=body)

        try:
            return _update_managed_settings(payload=payload, execute=execute)
        except ValidationError as exc:
            raise KnowledgeFSProductRemoteError("KnowledgeFS returned an invalid settings response") from exc

    def list_sources(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        cursor: str | None = None,
        limit: int = 50,
    ) -> KnowledgeFSSourceListResponse:
        raw = self._interactive(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            operation_id="listSources",
            query=(
                *((("cursor", cursor),) if cursor else ()),
                ("limit", str(limit)),
            ),
        )
        return KnowledgeFSSourceListResponse.model_validate(raw)

    def create_source(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        payload: KnowledgeFSSourceCreatePayload,
    ) -> KnowledgeFSSourceResponse:
        raw = self._interactive(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            operation_id="createSource",
            payload=payload,
        )
        return KnowledgeFSSourceResponse.model_validate(raw)

    def get_source(
        self, *, tenant_id: str, account_id: str, control_space_id: str, source_id: str
    ) -> KnowledgeFSSourceResponse:
        raw = self._interactive_child(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            operation_id="getSource",
            resource_id=source_id,
            path_parameters=(("sourceId", source_id),),
        )
        return KnowledgeFSSourceResponse.model_validate(raw)

    def update_source(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        source_id: str,
        payload: KnowledgeFSSourceUpdatePayload,
    ) -> KnowledgeFSSourceResponse:
        raw = self._interactive_child(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            operation_id="updateSource",
            resource_id=source_id,
            path_parameters=(("sourceId", source_id),),
            payload=payload,
        )
        return KnowledgeFSSourceResponse.model_validate(raw)

    def list_source_providers(
        self, *, tenant_id: str, account_id: str, control_space_id: str
    ) -> KnowledgeFSSourceProviderListResponse:
        raw = self._interactive(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            operation_id="listSourceProviders",
        )
        return KnowledgeFSSourceProviderListResponse.model_validate(raw)

    def create_source_connection(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        payload: KnowledgeFSSourceConnectionCreatePayload,
    ) -> KnowledgeFSSourceConnectionResponse:
        raw = self._interactive(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            operation_id="createSourceConnection",
            payload=payload,
        )
        return KnowledgeFSSourceConnectionResponse.model_validate(raw)

    def list_source_connections(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        cursor: str | None,
        limit: int,
    ) -> KnowledgeFSSourceConnectionListResponse:
        query = (("limit", str(limit)),) + ((("cursor", cursor),) if cursor else ())
        raw = self._interactive(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            operation_id="listSourceConnections",
            query=query,
        )
        return KnowledgeFSSourceConnectionListResponse.model_validate(raw)

    def import_selected_source_crawl(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        source_id: str,
        payload: KnowledgeFSCrawlImportPayload,
        idempotency_key: str,
    ) -> KnowledgeFSSourceWorkflowResponse:
        raw = self._interactive_child(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            operation_id="importSelectedSourceCrawl",
            resource_id=source_id,
            path_parameters=(("sourceId", source_id),),
            payload=payload,
            headers=(("Idempotency-Key", idempotency_key),),
        )
        return KnowledgeFSSourceWorkflowResponse.model_validate(raw)

    def create_namespace_source_preview(
        self, *, tenant_id: str, account_id: str, payload: KnowledgeFSNamespacePreviewCreatePayload
    ) -> KnowledgeFSNamespacePreviewJobResponse:
        return KnowledgeFSNamespacePreviewJobResponse.model_validate(
            self._namespace_interactive(
                tenant_id=tenant_id,
                account_id=account_id,
                operation_id="createNamespaceSourcePreview",
                payload=payload,
            )
        )

    def get_namespace_source_preview(
        self, *, tenant_id: str, account_id: str, job_id: str
    ) -> KnowledgeFSNamespacePreviewJobResponse:
        return KnowledgeFSNamespacePreviewJobResponse.model_validate(
            self._namespace_interactive(
                tenant_id=tenant_id,
                account_id=account_id,
                operation_id="getNamespaceSourcePreview",
                path_parameters=(("jobId", job_id),),
            )
        )

    def cancel_namespace_source_preview(
        self, *, tenant_id: str, account_id: str, job_id: str
    ) -> KnowledgeFSNamespacePreviewJobResponse:
        return KnowledgeFSNamespacePreviewJobResponse.model_validate(
            self._namespace_interactive(
                tenant_id=tenant_id,
                account_id=account_id,
                operation_id="cancelNamespaceSourcePreview",
                path_parameters=(("jobId", job_id),),
            )
        )

    def consume_namespace_source_preview(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        source_id: str,
        payload: KnowledgeFSNamespacePreviewConsumePayload,
        idempotency_key: str,
    ) -> KnowledgeFSNamespacePreviewImportResponse:
        return KnowledgeFSNamespacePreviewImportResponse.model_validate(
            self._interactive_child(
                tenant_id=tenant_id,
                account_id=account_id,
                control_space_id=control_space_id,
                operation_id="consumeNamespaceSourcePreview",
                resource_id=source_id,
                path_parameters=(("sourceId", source_id),),
                payload=payload,
                headers=(("Idempotency-Key", idempotency_key),),
            )
        )

    def import_source_workflow(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        source_id: str,
        payload: KnowledgeFSSourceWorkflowImportPayload,
        idempotency_key: str,
    ) -> KnowledgeFSSourceWorkflowResponse:
        raw = self._interactive_child(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            operation_id="importSourceWorkflow",
            resource_id=source_id,
            path_parameters=(("sourceId", source_id),),
            payload=payload,
            headers=(("Idempotency-Key", idempotency_key),),
        )
        return KnowledgeFSSourceWorkflowResponse.model_validate(raw)

    def get_source_sync_policy(
        self, *, tenant_id: str, account_id: str, control_space_id: str, source_id: str
    ) -> KnowledgeFSSourceSyncPolicyResponse:
        raw = self._interactive_child(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            operation_id="getSourceSyncPolicy",
            resource_id=source_id,
            path_parameters=(("sourceId", source_id),),
        )
        return KnowledgeFSSourceSyncPolicyResponse.model_validate(raw)

    def update_source_sync_policy(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        source_id: str,
        payload: KnowledgeFSSourceSyncPolicyPayload,
    ) -> KnowledgeFSSourceSyncPolicyResponse:
        raw = self._interactive_child(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            operation_id="updateSourceSyncPolicy",
            resource_id=source_id,
            path_parameters=(("sourceId", source_id),),
            payload=payload,
        )
        return KnowledgeFSSourceSyncPolicyResponse.model_validate(raw)

    def get_source_workflow(
        self, *, tenant_id: str, account_id: str, control_space_id: str, run_id: str
    ) -> KnowledgeFSSourceWorkflowResponse:
        raw = self._interactive_child(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            operation_id="getSourceWorkflow",
            resource_id=run_id,
            path_parameters=(("runId", run_id),),
        )
        return KnowledgeFSSourceWorkflowResponse.model_validate(raw)

    def execute_service(
        self,
        *,
        profile: KnowledgeFSServiceApiProfile,
        operation_id: str,
        payload: BaseModel | None = None,
        query: tuple[tuple[str, str], ...] = (),
        bind_space_in_body: bool = False,
        resource_id: str | None = None,
        path_parameters: tuple[tuple[str, str], ...] = (),
        headers: tuple[tuple[str, str], ...] = (),
    ) -> JsonValue:
        _assert_json_bff_ready(operation_id)
        if (
            operation_id in {"createResearchTask", "planResearchTask"}
            and isinstance(payload, KnowledgeFSResearchTaskCreatePayload | KnowledgeFSResearchTaskPlanPayload)
            and payload.query_images
        ):
            validate_service_query_image_references(
                profile=profile,
                upload_file_ids=[image.upload_file_id for image in payload.query_images],
            )
        issued = self._broker.issue_service(profile=profile, operation_id=operation_id, resource_id=resource_id)
        return self._execute(
            operation_id=operation_id,
            namespace_id=profile.tenant_id,
            knowledge_space_id=profile.knowledge_space_id,
            knowledge_space_revision=profile.knowledge_space_revision,
            capability_token=issued.token,
            trace_id=issued.trace_id,
            payload=payload,
            query=query,
            bind_space_in_body=bind_space_in_body,
            resource_id=resource_id,
            path_parameters=path_parameters,
            headers=headers,
        )

    def _interactive(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        operation_id: str,
        payload: BaseModel | None = None,
        query: tuple[tuple[str, str], ...] = (),
        bind_space_in_body: bool = False,
        resource_id: str | None = None,
        path_parameters: tuple[tuple[str, str], ...] = (),
        headers: tuple[tuple[str, str], ...] = (),
    ) -> JsonValue:
        _assert_json_bff_ready(operation_id)
        issued = self._broker.issue_interactive(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            operation_id=operation_id,
            resource_id=resource_id,
        )
        return self._execute(
            operation_id=operation_id,
            namespace_id=tenant_id,
            knowledge_space_id=issued.knowledge_space_id,
            knowledge_space_revision=issued.knowledge_space_revision,
            capability_token=issued.token,
            trace_id=issued.trace_id,
            payload=payload,
            query=query,
            bind_space_in_body=bind_space_in_body,
            resource_id=resource_id,
            path_parameters=path_parameters,
            headers=headers,
        )

    def _namespace_interactive(
        self,
        *,
        tenant_id: str,
        account_id: str,
        operation_id: str,
        payload: BaseModel | None = None,
        path_parameters: tuple[tuple[str, str], ...] = (),
    ) -> JsonValue:
        _assert_json_bff_ready(operation_id)
        issued = self._broker.issue_namespace_interactive(
            tenant_id=tenant_id, account_id=account_id, operation_id=operation_id
        )
        return self._execute(
            operation_id=operation_id,
            namespace_id=tenant_id,
            knowledge_space_id=tenant_id,
            knowledge_space_revision=0,
            capability_token=issued.token,
            trace_id=issued.trace_id,
            payload=payload,
            query=(),
            bind_space_in_body=False,
            resource_id=None,
            path_parameters=path_parameters,
            headers=(),
        )

    def _interactive_child(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        operation_id: str,
        resource_id: str,
        payload: BaseModel | None = None,
        query: tuple[tuple[str, str], ...] = (),
        bind_space_in_body: bool = False,
        path_parameters: tuple[tuple[str, str], ...] = (),
        headers: tuple[tuple[str, str], ...] = (),
    ) -> JsonValue:
        return self._interactive(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            operation_id=operation_id,
            resource_id=resource_id,
            payload=payload,
            query=query,
            bind_space_in_body=bind_space_in_body,
            path_parameters=path_parameters,
            headers=headers,
        )

    def _execute(
        self,
        *,
        operation_id: str,
        namespace_id: str,
        knowledge_space_id: str,
        knowledge_space_revision: int,
        capability_token: str,
        trace_id: str,
        payload: BaseModel | None,
        query: tuple[tuple[str, str], ...],
        bind_space_in_body: bool,
        resource_id: str | None,
        path_parameters: tuple[tuple[str, str], ...],
        headers: tuple[tuple[str, str], ...],
    ) -> JsonValue:
        operation = KNOWLEDGE_FS_PRODUCT_OPERATIONS[operation_id]
        if operation.kfs_path is None:
            raise KnowledgeFSOperationUnavailableError(f"KnowledgeFS operation is unavailable: {operation_id}")
        path = _resolve_product_path(
            template=operation.kfs_path,
            knowledge_space_id=knowledge_space_id,
            resource_id=resource_id,
            resource_resolver=operation.resource_resolver,
            path_parameters=path_parameters,
        )
        remote_payload: JsonValue | None = (
            payload.model_dump(mode="json", exclude_none=True, by_alias=True) if payload is not None else None
        )
        if operation_id == "updateSpace":
            if knowledge_space_revision <= 0 or not isinstance(payload, KnowledgeFSSpaceUpdatePayload):
                raise KnowledgeFSOperationUnavailableError("KnowledgeFS metadata revision is not available")
            remote_payload = {"expectedRevision": knowledge_space_revision}
            if payload.name is not None:
                remote_payload["name"] = payload.name
            if payload.icon is not None:
                remote_payload["iconRef"] = payload.icon
            if payload.description is not None:
                remote_payload["description"] = payload.description
        if bind_space_in_body:
            if not isinstance(remote_payload, dict):
                raise KnowledgeFSOperationUnavailableError("KnowledgeFS request body binding is unavailable")
            remote_payload["knowledgeSpaceId"] = knowledge_space_id
        if operation.resource_resolver in {"job", "query", "research_task"} and not path.startswith(
            "/knowledge-spaces/"
        ):
            query = (*query, ("knowledgeSpaceId", knowledge_space_id))
        return self._remote.execute_json(
            KnowledgeFSRemoteJSONRequest(
                operation_id=operation_id,
                method=operation.method,
                path=path,
                namespace_id=namespace_id,
                knowledge_space_id=knowledge_space_id,
                capability_token=capability_token,
                trace_id=trace_id,
                payload=remote_payload,
                query=query,
                headers=headers,
            )
        )


def _knowledge_fs_query(*items: tuple[str, object | None]) -> tuple[tuple[str, str], ...]:
    def serialize(value: object) -> str:
        if isinstance(value, bool):
            return "true" if value else "false"
        return str(value)

    return tuple((name, serialize(value)) for name, value in items if value is not None)


def _assert_ready(operation_id: str) -> None:
    if not is_product_operation_ready(operation_id):
        raise KnowledgeFSOperationUnavailableError(f"KnowledgeFS operation is unavailable: {operation_id}")


def _assert_json_bff_ready(operation_id: str) -> None:
    _assert_ready(operation_id)
    if KNOWLEDGE_FS_PRODUCT_OPERATIONS[operation_id].transport != "json":
        raise KnowledgeFSOperationUnavailableError(
            f"KnowledgeFS operation does not allow the buffered JSON BFF: {operation_id}"
        )


def _assert_sse_bff_ready(operation_id: str) -> None:
    _assert_ready(operation_id)
    if KNOWLEDGE_FS_PRODUCT_OPERATIONS[operation_id].transport != "sse":
        raise KnowledgeFSOperationUnavailableError(
            f"KnowledgeFS operation does not allow the streaming BFF: {operation_id}"
        )


__all__ = ["KnowledgeFSDataFacade"]


def _update_managed_settings(
    *,
    payload: KnowledgeFSSettingsPayload,
    execute: Callable[[str, BaseModel | None], JsonValue],
) -> KnowledgeFSSettingsUpdateResponse:
    """Apply a Service API settings change by the rule every transport follows."""
    current = KnowledgeFSSettingsResponse.model_validate(execute("getSettings", None))
    try:
        step = plan_settings_change(
            revision=current.revision,
            active=ActiveProfileRevisions(
                embedding=current.active_profile_revisions.embedding,
                retrieval=current.active_profile_revisions.retrieval,
            ),
            change=_SETTINGS_CHANGE.validate_python(payload.model_dump(by_alias=False)),
        )
    except SpaceSettingsRevisionConflictError as error:
        raise KnowledgeFSProductRequestRejectedError(
            status_code=409, failure=settings_revision_conflict_failure()
        ) from error
    except SpaceSettingsChangeRejectedError as error:
        raise KnowledgeFSProductRequestRejectedError(status_code=422) from error
    except SpaceSettingsRetrievalProfileUnavailableError as error:
        raise KnowledgeFSOperationUnavailableError(str(error)) from error
    applied: type[BaseModel]
    match step:
        case DraftEdit():
            return KnowledgeFSSettingsUpdateResponse(
                settings=KnowledgeFSSettingsResponse.model_validate(execute("updateSettings", payload))
            )
        case EmbeddingProfileReplacement():
            migration_raw = execute("updateEmbeddingProfile", payload.embedding)
            applied = KnowledgeFSEmbeddingSettingsResponse
        case RetrievalProfileReplacement(expected_revision=expected_revision):
            migration_raw = execute(
                "updateRetrievalProfile",
                KnowledgeFSRetrievalProfileUpdatePayload.model_validate(
                    {"expected_revision": expected_revision, "profile": payload.retrieval}
                ),
            )
            applied = KnowledgeFSRetrievalSettingsResponse
    if isinstance(migration_raw, dict) and ("runState" in migration_raw or "run_state" in migration_raw):
        return KnowledgeFSSettingsUpdateResponse(
            migration=KnowledgeFSProfileMigrationResponse.model_validate(migration_raw), settings=current
        )
    applied.model_validate(migration_raw)
    return KnowledgeFSSettingsUpdateResponse(
        settings=KnowledgeFSSettingsResponse.model_validate(execute("getSettings", None))
    )
