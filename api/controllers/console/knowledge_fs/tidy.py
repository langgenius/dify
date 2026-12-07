"""Console routes of Tidy: reviewing duplicate, similar and conflicting passages of a knowledge base."""

from flask_restx import Resource
from pydantic import AliasChoices, AliasGenerator, BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_snake

from controllers.common.schema import query_params_from_model, register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.flask_admission import console_account_admission
from controllers.console.knowledge_fs.error import (
    KNOWLEDGE_FS_SPACE_CALL_ERRORS,
    KnowledgeFSConflictHTTPError,
    KnowledgeFSResourceNotFoundHTTPError,
    knowledge_fs_space_call_errors,
)
from controllers.console.knowledge_fs.request_checks import knowledge_fs_enabled, knowledge_fs_validate
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext
from services.knowledge_fs.tidy.contracts import (
    TIDY_FINDING_CURSOR_PATTERN,
    TidyAction,
    TidyActionName,
    TidyFindingFilter,
    TidyFindingKind,
    TidyFindingStatus,
    TidyFurtherAction,
    TidyFurtherActionName,
    TidyScanFilter,
    TidyScanState,
    TidySettingsChange,
    TidySettingsError,
)


class KnowledgeFSTidySettingsPayload(BaseModel):
    enabled: bool
    # Conflict detection calls the space's reasoning model; duplicate detection never does.
    conflicts: bool | None = None
    expectedRevision: int = Field(ge=0)  # noqa: N815  # Public field name.
    acknowledgeTokenUsage: bool = False  # noqa: N815  # Public field name.

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def require_acknowledgment(self) -> "KnowledgeFSTidySettingsPayload":
        """Accept enabling billable conflict detection only with explicit token acknowledgment."""
        if self.enabled and self.conflicts is not False and not self.acknowledgeTokenUsage:
            raise ValueError("Acknowledge model token usage before enabling conflict detection")
        return self

    def to_change(self) -> TidySettingsChange:
        return TidySettingsChange(
            enabled=self.enabled,
            conflicts=self.conflicts,
            expected_revision=self.expectedRevision,
            acknowledge_token_usage=self.acknowledgeTokenUsage,
        )


class KnowledgeFSTidyFindingQuery(BaseModel):
    """Query of the findings list; ``cursor`` is the previous page's ``nextCursor``. Unknown keys are refused."""

    cursor: str | None = Field(default=None, pattern=TIDY_FINDING_CURSOR_PATTERN)
    status: TidyFindingStatus | None = None
    kind: TidyFindingKind | None = None

    model_config = ConfigDict(extra="forbid")

    def to_filter(self) -> TidyFindingFilter:
        return TidyFindingFilter(cursor=self.cursor, status=self.status, kind=self.kind)


class KnowledgeFSTidyScanQuery(BaseModel):
    """Query of the scans list; ``cursor`` is the previous page's ``nextCursor``. Unknown keys are refused."""

    # KnowledgeFS accepts a UUID here (`format: uuid`); the pattern says so in the generated schema.
    cursor: str | None = Field(
        default=None,
        min_length=36,
        max_length=36,
        pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$",
    )
    state: TidyScanState | None = None

    model_config = ConfigDict(extra="forbid")

    def to_filter(self) -> TidyScanFilter:
        return TidyScanFilter(cursor=self.cursor, state=self.state)


class KnowledgeFSTidyFurtherAction(BaseModel):
    """Another finding settled in the same transaction as the one the request addresses."""

    findingId: str = Field(pattern=r"^[a-f0-9]{64}$")  # noqa: N815  # Public field name.
    expectedRevision: int = Field(gt=0)  # noqa: N815  # Public field name.
    action: TidyFurtherActionName
    documentId: str | None = None  # noqa: N815  # Public field name.

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def require_document(self) -> "KnowledgeFSTidyFurtherAction":
        """A document disable must explicitly identify the selected evidence side."""
        if self.action == TidyFurtherActionName.DISABLE_DOCUMENT and not self.documentId:
            raise ValueError("Choose the document to disable")
        return self

    def to_action(self) -> TidyFurtherAction:
        return TidyFurtherAction(
            finding_id=self.findingId,
            expected_revision=self.expectedRevision,
            action=self.action,
            document_id=self.documentId,
        )


class KnowledgeFSTidyActionPayload(BaseModel):
    expectedRevision: int = Field(gt=0)  # noqa: N815  # Public field name.
    action: TidyActionName
    documentId: str | None = None  # noqa: N815  # Public field name.
    # ``adopt`` only: ``documentId`` is the side that is right, and this text replaces the
    # conflicting passage of the other document. Only the knowledge base's indexed copy changes.
    replacement: str | None = Field(default=None, min_length=1, max_length=20_000)
    # Applied with this action, all or none: a keep-one merge disables every other copy at once.
    also: list[KnowledgeFSTidyFurtherAction] | None = Field(default=None, min_length=1, max_length=63)

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def require_document(self) -> "KnowledgeFSTidyActionPayload":
        """Actions on one evidence side must explicitly identify the side the user selected."""
        if self.action == TidyActionName.DISABLE_DOCUMENT and not self.documentId:
            raise ValueError("Choose the document to disable")
        if self.action == TidyActionName.ADOPT and not (
            self.documentId and self.replacement and self.replacement.strip()
        ):
            raise ValueError("Choose the document to keep and the new wording")
        if self.action != TidyActionName.ADOPT and self.replacement is not None:
            raise ValueError("Only adopting a side rewrites a passage")
        if self.also and self.action in (TidyActionName.UNDO, TidyActionName.ADOPT):
            raise ValueError("Undo or adopt one finding at a time")
        return self

    def to_action(self) -> TidyAction:
        return TidyAction(
            expected_revision=self.expectedRevision,
            action=self.action,
            document_id=self.documentId,
            replacement=self.replacement,
            also=None if self.also is None else tuple(further.to_action() for further in self.also),
        )


class _TidyResponse(ResponseModel):
    """A Tidy response body: camelCase on the wire, read from the snake_case result records."""

    model_config = ConfigDict(
        alias_generator=AliasGenerator(validation_alias=lambda name: AliasChoices(name, to_snake(name)))
    )


class KnowledgeFSTidySettingsResponse(_TidyResponse):
    enabled: bool
    conflicts: bool
    revision: int
    lastError: TidySettingsError | None  # noqa: N815  # Public field name.
    updatedAt: str  # noqa: N815  # Public field name.


class KnowledgeFSTidyFindingCountResponse(_TidyResponse):
    status: TidyFindingStatus
    kind: TidyFindingKind
    count: int


class KnowledgeFSTidyDocumentProgressResponse(_TidyResponse):
    pending: int
    scanning: int
    complete: int
    failed: int


class KnowledgeFSTidyCurrentScanResponse(_TidyResponse):
    """How far the scanner is through the document it is scanning now."""

    documentId: str  # noqa: N815  # Public field name.
    title: str
    passagesDone: int  # noqa: N815  # Public field name.
    passagesTotal: int  # noqa: N815  # Public field name.


class KnowledgeFSTidySummaryResponse(_TidyResponse):
    findings: list[KnowledgeFSTidyFindingCountResponse]
    documents: KnowledgeFSTidyDocumentProgressResponse
    modelCalls: int  # noqa: N815  # Public field name.
    current: KnowledgeFSTidyCurrentScanResponse | None = None


class KnowledgeFSTidyEvidenceResponse(_TidyResponse):
    documentId: str  # noqa: N815  # Public field name.
    revision: int
    title: str
    chunkId: str  # noqa: N815  # Public field name.
    start: int
    end: int
    text: str


class KnowledgeFSTidyFindingResponse(_TidyResponse):
    id: str
    kind: TidyFindingKind
    left: KnowledgeFSTidyEvidenceResponse
    right: KnowledgeFSTidyEvidenceResponse
    reason: str
    similarity: float | None
    status: TidyFindingStatus
    revision: int
    actionId: str | None  # noqa: N815  # Public field name.
    createdAt: str  # noqa: N815  # Public field name.
    stale: bool = False


class KnowledgeFSTidyDocumentCardResponse(_TidyResponse):
    """What the review page shows about a document a finding quotes."""

    title: str
    mimeType: str  # noqa: N815  # Public field name.
    sizeBytes: int  # noqa: N815  # Public field name.
    publishedAt: str  # noqa: N815  # Public field name.
    enabled: bool


class KnowledgeFSTidyFindingListResponse(_TidyResponse):
    items: list[KnowledgeFSTidyFindingResponse]
    nextCursor: str | None  # noqa: N815  # Public field name.
    # Keyed by document id; absent from KnowledgeFS releases before document cards existed.
    documents: dict[str, KnowledgeFSTidyDocumentCardResponse] = Field(default_factory=dict)


class KnowledgeFSTidyScanResponse(_TidyResponse):
    documentId: str  # noqa: N815  # Public field name.
    title: str
    state: TidyScanState
    windows: int
    modelCalls: int  # noqa: N815  # Public field name.
    error: str | None


class KnowledgeFSTidyScanListResponse(_TidyResponse):
    items: list[KnowledgeFSTidyScanResponse]
    nextCursor: str | None  # noqa: N815  # Public field name.


class KnowledgeFSTidyRetryResponse(_TidyResponse):
    resumed: int


register_schema_models(
    console_ns,
    KnowledgeFSTidySettingsPayload,
    KnowledgeFSTidyActionPayload,
    KnowledgeFSTidyFindingQuery,
    KnowledgeFSTidyScanQuery,
)
register_response_schema_models(
    console_ns,
    KnowledgeFSTidySettingsResponse,
    KnowledgeFSTidySummaryResponse,
    KnowledgeFSTidyFindingResponse,
    KnowledgeFSTidyFindingListResponse,
    KnowledgeFSTidyScanListResponse,
    KnowledgeFSTidyRetryResponse,
)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/tidy/settings")
class KnowledgeFSTidySettingsApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.response(200, "Tidy result", console_ns.models[KnowledgeFSTidySettingsResponse.__name__])
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext, control_space_id: str):
        """Read whether Tidy and its conflict detection are on for the knowledge base, with the settings revision."""
        with knowledge_fs_space_call_errors():
            settings = application_services().knowledge_fs.tidy.get_settings(
                context=request_context, control_space_id=control_space_id
            )
        return dump_response(KnowledgeFSTidySettingsResponse, settings)

    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.response(200, "Tidy result", console_ns.models[KnowledgeFSTidySettingsResponse.__name__])
    @console_ns.expect(console_ns.models[KnowledgeFSTidySettingsPayload.__name__])
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSTidySettingsPayload)
    def patch(self, payload: KnowledgeFSTidySettingsPayload, request_context: RequestContext, control_space_id: str):
        """Turn Tidy or its conflict detection on or off; needs edit permission and the current revision."""
        with knowledge_fs_space_call_errors():
            settings = application_services().knowledge_fs.tidy.update_settings(
                context=request_context, control_space_id=control_space_id, change=payload.to_change()
            )
        return dump_response(KnowledgeFSTidySettingsResponse, settings)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/tidy/summary")
class KnowledgeFSTidySummaryApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.response(200, "Tidy result", console_ns.models[KnowledgeFSTidySummaryResponse.__name__])
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext, control_space_id: str):
        """Count findings by status and kind, and report scan progress and model calls so far."""
        with knowledge_fs_space_call_errors():
            summary = application_services().knowledge_fs.tidy.get_summary(
                context=request_context, control_space_id=control_space_id
            )
        return dump_response(KnowledgeFSTidySummaryResponse, summary)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/tidy/findings")
class KnowledgeFSTidyFindingsApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.response(200, "Tidy result", console_ns.models[KnowledgeFSTidyFindingListResponse.__name__])
    @console_ns.doc(params=query_params_from_model(KnowledgeFSTidyFindingQuery))
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSTidyFindingQuery)
    def get(self, query: KnowledgeFSTidyFindingQuery, request_context: RequestContext, control_space_id: str):
        """List a page of findings (duplicate, similar, conflict), optionally by status and kind.

        Unknown query parameters and malformed cursors are answered 400.
        """
        with knowledge_fs_space_call_errors():
            page = application_services().knowledge_fs.tidy.list_findings(
                context=request_context, control_space_id=control_space_id, filters=query.to_filter()
            )
        return dump_response(KnowledgeFSTidyFindingListResponse, page)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/tidy/scans")
class KnowledgeFSTidyScansApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.response(200, "Tidy result", console_ns.models[KnowledgeFSTidyScanListResponse.__name__])
    @console_ns.doc(params=query_params_from_model(KnowledgeFSTidyScanQuery))
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSTidyScanQuery)
    def get(self, query: KnowledgeFSTidyScanQuery, request_context: RequestContext, control_space_id: str):
        """List a page of per-document scan records, optionally by state.

        Unknown query parameters and malformed cursors are answered 400.
        """
        with knowledge_fs_space_call_errors():
            page = application_services().knowledge_fs.tidy.list_scans(
                context=request_context, control_space_id=control_space_id, filters=query.to_filter()
            )
        return dump_response(KnowledgeFSTidyScanListResponse, page)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/tidy/findings/<string:finding_id>/actions")
class KnowledgeFSTidyActionApi(Resource):
    # A conflict carries ``details.parameters.status`` when a passage could not be rewritten.
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.response(200, "Tidy result", console_ns.models[KnowledgeFSTidyFindingResponse.__name__])
    @console_ns.expect(console_ns.models[KnowledgeFSTidyActionPayload.__name__])
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSTidyActionPayload)
    def post(
        self,
        payload: KnowledgeFSTidyActionPayload,
        request_context: RequestContext,
        control_space_id: str,
        finding_id: str,
    ):
        """Act on one finding: dismiss, mark reviewed, disable a document, adopt a side, or undo.

        A conflict (409) carries ``details.parameters.status`` when a passage could not be rewritten.
        """
        with knowledge_fs_space_call_errors():
            finding = application_services().knowledge_fs.tidy.act_on_finding(
                context=request_context,
                control_space_id=control_space_id,
                finding_id=finding_id,
                action=payload.to_action(),
            )
        return dump_response(KnowledgeFSTidyFindingResponse, finding)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/tidy/retry")
class KnowledgeFSTidyRetryApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.response(200, "Tidy result", console_ns.models[KnowledgeFSTidyRetryResponse.__name__])
    @console_account_admission()
    @knowledge_fs_enabled
    def post(self, request_context: RequestContext, control_space_id: str):
        """Retry the knowledge base's Tidy scans and report how many were resumed."""
        with knowledge_fs_space_call_errors():
            result = application_services().knowledge_fs.tidy.retry_scans(
                context=request_context, control_space_id=control_space_id
            )
        return dump_response(KnowledgeFSTidyRetryResponse, result)
