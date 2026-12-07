"""Quality use cases: authorize each operation on the knowledge base, then forward it."""

from dataclasses import replace
from itertools import islice

from machinery.context import RequestContext
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.quality.contracts import (
    AnswerTrace,
    BadCase,
    BadCaseChange,
    BadCasePage,
    BadCaseReport,
    BadCaseTraceReference,
    EvidenceLookup,
    EvidenceMatch,
    GoldenQuestion,
    GoldenQuestionDraft,
    GoldenQuestionEdit,
    GoldenQuestionImport,
    GoldenQuestionImportResult,
    GoldenQuestionPage,
    KnowledgeFSTraceSource,
    QualityGateway,
    QualityReplay,
    QualityReplayFilter,
    QualityReplayPage,
    QualityReplayRequest,
    TraceEntryPage,
    TraceEntryView,
    TracePage,
    TraceSummary,
)
from services.knowledge_fs.query_image_previews.contracts import QueryImage, QueryImagePreviews, with_previews
from services.knowledge_fs.space_access.contracts import SpaceAccess, SpaceGrant


class QualityService:
    def __init__(
        self, *, space_access: SpaceAccess, gateway: QualityGateway, query_image_previews: QueryImagePreviews
    ) -> None:
        self._space_access = space_access
        self._gateway = gateway
        self._query_image_previews = query_image_previews

    def list_traces(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        cursor: str | None,
        source: KnowledgeFSTraceSource | None,
    ) -> TracePage:
        """List recorded retrieval runs, with previews of the query images the reader still owns."""
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.LIST_TRACES)
        page = self._gateway.list_traces(grant=grant, cursor=cursor, source=source)
        images = self._shown(context, [image for trace in page.data for image in trace.query_images])
        return replace(page, data=_with_images(page.data, images))

    def get_trace(self, *, context: RequestContext, control_space_id: str, trace_id: str) -> AnswerTrace:
        """Read one recorded retrieval run, with previews of the query images the reader still owns."""
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.GET_TRACE, resource_id=trace_id)
        trace = self._gateway.get_trace(grant=grant, trace_id=trace_id)
        return replace(trace, query_images=self._shown(context, trace.query_images))

    def list_trace_entries(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        trace_id: str,
        view: TraceEntryView,
        limit: int,
        cursor: str | None,
    ) -> TraceEntryPage:
        """List the evidence, the conflicts or the missing evidence of one recorded retrieval run."""
        match view:
            case TraceEntryView.CONFLICTS:
                operation = KnowledgeFSOperation.LIST_TRACE_CONFLICTS
            case TraceEntryView.EVIDENCE:
                operation = KnowledgeFSOperation.LIST_TRACE_EVIDENCE
            case TraceEntryView.MISSING:
                operation = KnowledgeFSOperation.LIST_TRACE_MISSING
        grant = self._grant(context, control_space_id, operation, resource_id=trace_id)
        return self._gateway.list_trace_entries(grant=grant, trace_id=trace_id, limit=limit, cursor=cursor)

    def list_golden_questions(
        self, *, context: RequestContext, control_space_id: str, limit: int, cursor: str | None
    ) -> GoldenQuestionPage:
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.LIST_GOLDEN_QUESTIONS)
        return self._gateway.list_golden_questions(grant=grant, limit=limit, cursor=cursor)

    def create_golden_question(
        self, *, context: RequestContext, control_space_id: str, draft: GoldenQuestionDraft
    ) -> GoldenQuestion:
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.CREATE_GOLDEN_QUESTION)
        return self._gateway.create_golden_question(grant=grant, draft=draft)

    def update_golden_question(
        self, *, context: RequestContext, control_space_id: str, question_id: str, edit: GoldenQuestionEdit
    ) -> GoldenQuestion:
        grant = self._grant(
            context, control_space_id, KnowledgeFSOperation.UPDATE_GOLDEN_QUESTION, resource_id=question_id
        )
        return self._gateway.update_golden_question(grant=grant, question_id=question_id, edit=edit)

    def delete_golden_question(self, *, context: RequestContext, control_space_id: str, question_id: str) -> None:
        grant = self._grant(
            context, control_space_id, KnowledgeFSOperation.DELETE_GOLDEN_QUESTION, resource_id=question_id
        )
        self._gateway.delete_golden_question(grant=grant, question_id=question_id)

    def match_evidence(
        self, *, context: RequestContext, control_space_id: str, lookup: EvidenceLookup
    ) -> EvidenceMatch:
        """Find the passages a golden question could expect, by evidence text or by node ids."""
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.MATCH_GOLDEN_QUESTION_EVIDENCE)
        return self._gateway.match_evidence(grant=grant, lookup=lookup)

    def import_golden_questions(
        self, *, context: RequestContext, control_space_id: str, rows: GoldenQuestionImport
    ) -> GoldenQuestionImportResult:
        """Create a golden question per row; a row whose evidence matches no passage becomes a draft."""
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.BULK_IMPORT_GOLDEN_QUESTIONS)
        return self._gateway.import_golden_questions(grant=grant, rows=rows)

    def list_bad_cases(
        self, *, context: RequestContext, control_space_id: str, limit: int, cursor: str | None
    ) -> BadCasePage:
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.LIST_QUALITY_BAD_CASES)
        return self._gateway.list_bad_cases(grant=grant, limit=limit, cursor=cursor)

    def create_bad_case(self, *, context: RequestContext, control_space_id: str, report: BadCaseReport) -> BadCase:
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.CREATE_QUALITY_BAD_CASE)
        return self._gateway.create_bad_case(grant=grant, report=report)

    def get_bad_case(self, *, context: RequestContext, control_space_id: str, bad_case_id: str) -> BadCase:
        grant = self._grant(
            context, control_space_id, KnowledgeFSOperation.GET_QUALITY_BAD_CASE, resource_id=bad_case_id
        )
        return self._gateway.get_bad_case(grant=grant, bad_case_id=bad_case_id)

    def update_bad_case(
        self, *, context: RequestContext, control_space_id: str, bad_case_id: str, change: BadCaseChange
    ) -> BadCase:
        grant = self._grant(
            context, control_space_id, KnowledgeFSOperation.UPDATE_QUALITY_BAD_CASE, resource_id=bad_case_id
        )
        return self._gateway.update_bad_case(grant=grant, bad_case_id=bad_case_id, change=change)

    def get_bad_case_trace_reference(
        self, *, context: RequestContext, control_space_id: str, bad_case_id: str
    ) -> BadCaseTraceReference:
        """Name the recorded run a bad case was filed for."""
        grant = self._grant(
            context,
            control_space_id,
            KnowledgeFSOperation.GET_QUALITY_BAD_CASE_TRACE_REFERENCE,
            resource_id=bad_case_id,
        )
        return self._gateway.get_bad_case_trace_reference(grant=grant, bad_case_id=bad_case_id)

    def create_replay(
        self, *, context: RequestContext, control_space_id: str, request: QualityReplayRequest, idempotency_key: str
    ) -> QualityReplay:
        """Queue a replay of golden questions; a repeated ``idempotency_key`` returns the first replay."""
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.CREATE_QUALITY_REPLAY)
        return self._gateway.create_replay(grant=grant, request=request, idempotency_key=idempotency_key)

    def list_replays(
        self, *, context: RequestContext, control_space_id: str, filters: QualityReplayFilter
    ) -> QualityReplayPage:
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.LIST_QUALITY_REPLAYS)
        return self._gateway.list_replays(grant=grant, filters=filters)

    def get_replay(
        self, *, context: RequestContext, control_space_id: str, run_id: str, evidence_item_id: str | None
    ) -> QualityReplay:
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.GET_QUALITY_REPLAY, resource_id=run_id)
        return self._gateway.get_replay(grant=grant, run_id=run_id, evidence_item_id=evidence_item_id)

    def _shown(
        self, context: RequestContext, images: tuple[QueryImage, ...] | list[QueryImage]
    ) -> tuple[QueryImage, ...]:
        return with_previews(
            images,
            previews=self._query_image_previews,
            workspace_id=context.active_workspace_id,
            account_id=context.account_id,
        )

    def _grant(
        self,
        context: RequestContext,
        control_space_id: str,
        operation: KnowledgeFSOperation,
        *,
        resource_id: str | None = None,
    ) -> SpaceGrant:
        return self._space_access.authorize(
            workspace_id=context.active_workspace_id,
            account_id=context.account_id,
            control_space_id=control_space_id,
            operation=operation,
            resource_id=resource_id,
        )


def _with_images(traces: tuple[TraceSummary, ...], images: tuple[QueryImage, ...]) -> tuple[TraceSummary, ...]:
    """Give each trace back its images from ``images``, which holds them in trace order."""
    remaining = iter(images)
    return tuple(replace(trace, query_images=tuple(islice(remaining, len(trace.query_images)))) for trace in traces)
