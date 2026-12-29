"""SQLAlchemy queries for Agent runtime logs and statistics."""

from __future__ import annotations

import hmac
import json
import logging
import mimetypes
import re
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from enum import Enum
from functools import partial
from itertools import batched
from pathlib import PurePosixPath
from tempfile import TemporaryFile
from types import MappingProxyType
from typing import Any, NotRequired, TextIO, TypedDict
from urllib.parse import parse_qs, unquote, urlsplit

import sqlalchemy as sa
from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.orm import Session, aliased, load_only, sessionmaker
from sqlalchemy.sql import Subquery

from configs import dify_config
from core.app.entities.app_invoke_entities import InvokeFrom
from core.app.file_access import DatabaseFileAccessController
from core.workflow.file_reference import build_file_reference
from core.workflow.node_execution_process_data import WORKFLOW_AGENT_BINDING_ID_KEY
from enums.creator import CreatorUserRole
from extensions.ext_storage import storage
from graphon.enums import WorkflowNodeExecutionStatus
from graphon.file import File, FileTransferMethod
from libs.datetime_utils import ensure_naive_utc, parse_time_range
from libs.helper import build_icon_url, convert_datetime_to_date, escape_like_pattern, to_timestamp
from machinery.context import RequestContext
from models.account import Account
from models.agent import Agent, AgentIconType, AgentKind, AgentStatus, WorkflowAgentNodeBinding
from models.agent_call import AgentCall, AgentCallContext
from models.enums import FeedbackFromSource, FeedbackRating, MessageStatus
from models.model import App, Conversation, EndUser, Message, MessageAgentThought, MessageFeedback, MessageFile, UploadFile
from models.tools import ToolFile
from models.workflow import (
    Workflow,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowRun,
    WorkflowType,
)
from repositories.agent.agent_runtime_app import (
    find_existing_agent_runtime_app,
    resolve_agent_runtime_app,
)
from repositories.conversation.lifecycle import mark_conversation_read
from repositories.file.icon_uploads import owned_icon_file_ids
from repositories.log_export_queries import execute_log_export_count, read_log_export_with_retry
from repositories.log_identity_queries import search_log_identities
from repositories.message_projection import snapshot_agent_thought
from services.agent.observability_contracts import (
    AGENT_LOG_DEBUGGER_SOURCE,
    AgentDailyStatistics,
    AgentLogExportCounts,
    AgentLogExportFilters,
    AgentLogExportQuery,
    AgentLogExportRow,
    AgentLogExportSource,
    AgentLogFeedback,
    AgentLogMessage,
    AgentLogMessagePage,
    AgentLogQuery,
    AgentObservabilityNotFoundError,
    AgentStatisticsAggregate,
    AgentStatisticsQuery,
    normalize_agent_log_export_source,
)
from services.agent_calls.contracts import TargetKind
from services.agent_calls.log_privacy import CALL_CONVERSATION_NAME_LIMIT, call_task_title
from services.agent_calls.logs import AgentStopMetadata, agent_log_outcome
from services.entities.log_identity import ConsoleLogIdentity
from services.entities.message_entities import MessageAgentThoughtRecord, MessageFileRecord

logger = logging.getLogger(__name__)
_LOG_EXPORT_BATCH_SIZE = 100
_WORKFLOW_END_USER_ROLES = (CreatorUserRole.END_USER, "end-user")
_WORKFLOW_END_USER_ROLE_VALUES = frozenset({CreatorUserRole.END_USER.value, "end-user"})


@dataclass(frozen=True)
class AgentLogQueryParams:
    page: int = 1
    limit: int = 20
    keyword: str | None = None
    statuses: tuple[str, ...] = ()
    sources: tuple[str, ...] = ()
    sort_by: str = "updated_at"
    sort_order: str = "desc"
    start: datetime | None = None
    end: datetime | None = None
    end_user_ids: tuple[str, ...] = ()
    account_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class AgentStatisticsQueryParams:
    source: str | None = None
    start: datetime | None = None
    end: datetime | None = None
    timezone: str = "UTC"


@dataclass(frozen=True)
class AgentSourceFilter:
    kind: str
    app_id: str | None = None
    workflow_id: str | None = None
    workflow_version: str | None = None
    node_id: str | None = None
    invoke_from: InvokeFrom | None = None
    direct_only: bool = False
    caller_source: str | None = None
    # None means no caller restriction. An empty selection must never widen the query.
    caller_ids: tuple[str, ...] | None = None


class _LogSource(TypedDict):
    """The authorized log owner, with display attributes that may reflect a visible caller."""

    id: str
    type: str
    app_id: str
    app_name: str
    app_icon_type: str | None
    app_icon: str | None
    app_icon_background: str | None
    workflow_id: str | None
    workflow_version: str | None
    node_id: str | None


class _LogRow(TypedDict):
    id: str
    conversation_id: str
    title: str
    is_sub_agent: bool
    caller_agent_name: NotRequired[str | None]
    source: _LogSource
    end_user_id: str | None
    end_user_session_id: NotRequired[str | None]
    account_id: str | None
    message_count: int
    user_rate: float | None
    operation_rate: float | None
    unread: bool
    status: str
    created_at: int | None
    updated_at: int | None


class _LogPage(TypedDict):
    data: list[_LogRow]
    page: int
    limit: int
    total: int
    has_more: bool


@dataclass(frozen=True)
class _CallerDisplay:
    """Visible immediate caller metadata, independent of the target's log identity."""

    name: str
    icon_type: AgentIconType | None
    icon: str | None
    icon_background: str | None


def _caller_source_id(tenant_id: str, agent_id: str, caller_id: str) -> str:
    """Derive a stable picker key bound to the target, never a grant to the caller's logs."""
    scope = f"agent-log-caller:{tenant_id}:{agent_id}:{caller_id}".encode()
    return "caller:" + hmac.digest(dify_config.SECRET_KEY.encode(), scope, "sha256").hex()


def _caller_display_rows(
    session: Session,
    tenant_id: str,
    rows: Sequence[tuple[str, str, AgentIconType | None, str | None, str | None]],
) -> dict[str, _CallerDisplay]:
    """Build names and icons only for admitted rows. Authorize and sign each upload once."""
    image_ids = owned_icon_file_ids(
        session,
        tenant_id=tenant_id,
        file_ids=(icon for _, _, kind, icon, _ in rows if kind == AgentIconType.IMAGE and icon),
    )
    images = {file_id: build_icon_url(AgentIconType.IMAGE, file_id) for file_id in image_ids}
    return {
        identifier: _CallerDisplay(
            name=name,
            icon_type=kind,
            icon=images.get(icon) if kind == AgentIconType.IMAGE and icon else icon,
            icon_background=background,
        )
        for identifier, name, kind, icon, background in rows
    }


class AgentObservabilityQueries:
    """Query and project Agent log and statistics data within the supplied session."""

    _SOURCE_ALIASES: dict[str, InvokeFrom] = {
        "api": InvokeFrom.SERVICE_API,
        "service-api": InvokeFrom.SERVICE_API,
        "service_api": InvokeFrom.SERVICE_API,
        "console": InvokeFrom.EXPLORE,
        "explore": InvokeFrom.EXPLORE,
        "explore-app": InvokeFrom.EXPLORE,
        "explore_app": InvokeFrom.EXPLORE,
        "web": InvokeFrom.WEB_APP,
        "web-app": InvokeFrom.WEB_APP,
        "web_app": InvokeFrom.WEB_APP,
        AGENT_LOG_DEBUGGER_SOURCE: InvokeFrom.DEBUGGER,
        "dev": InvokeFrom.DEBUGGER,
        "openapi": InvokeFrom.OPENAPI,
        "trigger": InvokeFrom.TRIGGER,
    }

    def __init__(self, session: Session, *, visible_callers: frozenset[str] | None = frozenset()) -> None:
        """Use visibility resolved before this read. None means unrestricted, empty means hidden."""
        self._session = session
        self._visible_callers = visible_callers

    @classmethod
    def resolve_source(cls, source: str | None) -> InvokeFrom | None:
        if not source or source == "all":
            return None
        normalized = source.strip().lower()
        if not normalized or normalized == "all":
            return None
        try:
            return cls._SOURCE_ALIASES[normalized]
        except KeyError as exc:
            raise ValueError(f"Unsupported source: {source}") from exc

    @classmethod
    def resolve_source_filter(cls, source: str | None) -> AgentSourceFilter:
        if not source or source.strip().lower() == "all":
            return AgentSourceFilter(kind="all")
        normalized = source.strip()
        lowered = normalized.lower()
        if lowered == "webapp":
            return AgentSourceFilter(kind="webapp")
        if lowered.startswith(("webapp:", "direct:")):
            app_id = normalized.split(":", 1)[1]
            if not app_id or ":" in app_id:
                raise ValueError(f"Unsupported source: {source}")
            return AgentSourceFilter(kind="webapp", app_id=app_id, direct_only=lowered.startswith("direct:"))
        if lowered.startswith("caller:"):
            return AgentSourceFilter(kind="caller", caller_source=normalized)
        if lowered == "workflow":
            return AgentSourceFilter(kind="workflow")
        if lowered.startswith("workflow:"):
            parts = normalized.split(":")
            if len(parts) == 2 and parts[1]:
                return AgentSourceFilter(kind="workflow", app_id=parts[1])
            if len(parts) < 5 or not all(parts[1:]):
                raise ValueError(f"Unsupported source: {source}")
            return AgentSourceFilter(
                kind="workflow",
                app_id=parts[1],
                workflow_id=parts[2],
                workflow_version=":".join(parts[3:-1]),
                node_id=parts[-1],
            )
        return AgentSourceFilter(kind="webapp", invoke_from=cls.resolve_source(source))

    @classmethod
    def resolve_source_filters(cls, sources: tuple[str, ...]) -> list[AgentSourceFilter]:
        if not sources:
            return [AgentSourceFilter(kind="all")]
        filters: list[AgentSourceFilter] = []
        for source in sources:
            source_filter = cls.resolve_source_filter(source)
            if source_filter.kind == "all":
                return [source_filter]
            filters.append(source_filter)
        return filters

    def _resolve_callers(self, app: App, agent_id: str, filters: list[AgentSourceFilter]) -> list[AgentSourceFilter]:
        """Match opaque selectors against currently visible incoming callers in one lookup."""
        requested = {f.caller_source for f in filters if f.kind == "caller"}
        if not requested:
            return filters
        selected = tuple(
            key
            for key in self._caller_rows(app, agent_id)
            if _caller_source_id(app.tenant_id, agent_id, key) in requested
        )
        return [f for f in filters if f.kind != "caller"] + [AgentSourceFilter(kind="webapp", caller_ids=selected)]

    def _log_source_filters(self, app: App, agent_id: str, sources: tuple[str, ...]) -> list[AgentSourceFilter]:
        """Preserve broad legacy selectors while scoping the named target to its direct logs."""
        filters = self.resolve_source_filters(sources)
        if any(
            f.kind == "webapp" and f.app_id in (None, app.id) and f.invoke_from is None and not f.direct_only
            for f in filters
        ):
            return [f for f in filters if f.invoke_from in (None, InvokeFrom.DEBUGGER) and f.kind != "caller"]
        return self._resolve_callers(app, agent_id, filters)

    @staticmethod
    def _message_status(message: Message) -> str:
        if message.error or message.status == MessageStatus.ERROR:
            return "failed"
        if message.status == MessageStatus.PAUSED:
            return "paused"
        return "success"

    @classmethod
    def _webapp_message(
        cls,
        message: Message,
        feedbacks: Sequence[MessageFeedback],
        thoughts: Sequence[MessageAgentThoughtRecord],
        message_files: Sequence[MessageFileRecord] = (),
    ) -> AgentLogMessage:
        """Detach one selected message with its ordered feedback, tool activity and attachments without further queries."""
        stopped, display_error = agent_log_outcome(
            message.error, AgentStopMetadata.from_storage(message.message_metadata_dict)
        )
        return AgentLogMessage(
            message_id=message.id,
            conversation_id=message.conversation_id,
            query=message.query,
            answer=cls._refresh_answer_file_urls(message.answer, message_files),
            status="stopped" if stopped else cls._message_status(message),
            error=display_error,
            from_end_user_id=message.from_end_user_id,
            from_account_id=message.from_account_id,
            feedback_enabled=True,
            feedbacks=tuple(
                AgentLogFeedback(rating=item.rating.value, content=item.content, from_source=item.from_source.value)
                for item in feedbacks
            ),
            agent_thoughts=tuple(thoughts),
            message_files=tuple(message_files),
            message_tokens=message.message_tokens,
            answer_tokens=message.answer_tokens,
            total_tokens=message.message_tokens + message.answer_tokens,
            total_price=str(message.total_price or Decimal(0)),
            currency=message.currency,
            latency=message.provider_response_latency,
            created_at=message.created_at,
            updated_at=message.updated_at,
        )

    @staticmethod
    def _refresh_answer_file_urls(answer: str, message_files: Sequence[MessageFileRecord]) -> str:
        signed_urls: dict[str, str] = {}
        for file in message_files:
            if not file.upload_file_id or not file.url:
                continue
            parsed = urlsplit(file.url)
            _, marker, resource = parsed.path.partition("/files/")
            if marker and {"timestamp", "nonce", "sign"} <= parse_qs(parsed.query).keys():
                signed_urls[marker + resource] = file.url
        if not answer or not signed_urls:
            return answer

        def replace_url(match: re.Match[str]) -> str:
            token = match.group("url")
            url = token.rstrip(".,;!?")
            try:
                _, marker, resource = urlsplit(url).path.partition("/files/")
            except ValueError:
                return match.group(0)
            replacement = signed_urls.get(marker + resource)
            if replacement is None:
                return match.group(0)
            return match.group("prefix") + replacement + token[len(url) :]

        return re.sub(
            r"""(?P<prefix>^|[\s(<\[`'"，。；！？、：“”‘’【】《》])"""
            r"""(?P<url>(?:https?://|/)[^\s<>()\[\]`'"，。；！？、：“”‘’【】《》]+)""",
            replace_url,
            answer,
        )

    def list_logs(self, *, app: App, agent_id: str, params: AgentLogQueryParams) -> _LogPage:
        """List the admitted Agent's conversations and direct node runs with their incoming delegation flag."""
        source_filters = self._log_source_filters(app, agent_id, params.sources)
        rows: list[_LogRow] = []
        for source_filter in source_filters:
            if source_filter.kind in {"all", "webapp"}:
                rows.extend(
                    self._list_webapp_conversation_logs(
                        app=app, agent_id=agent_id, params=params, source_filter=source_filter
                    )
                )
            if source_filter.kind in {"all", "workflow"}:
                rows.extend(
                    self._list_workflow_conversation_logs(
                        app=app,
                        agent_id=agent_id,
                        params=params,
                        source_filter=source_filter,
                    )
                )
        rows_by_scope = {(row["id"], row["source"]["id"]): row for row in rows}
        rows = list(rows_by_scope.values())
        sort_by = "created_at" if params.sort_by == "created_at" else "updated_at"
        rows.sort(key=lambda row: (row[sort_by] or 0, row["id"]), reverse=params.sort_order != "asc")

        total = len(rows)
        start = (params.page - 1) * params.limit
        end = start + params.limit
        page = rows[start:end]
        self._complete_delegated_titles(app=app, agent_id=agent_id, rows=page)
        self._attach_end_user_session_ids(tenant_id=app.tenant_id, rows=page)
        return {
            "data": page,
            "page": params.page,
            "limit": params.limit,
            "total": total,
            "has_more": end < total,
        }

    def _attach_end_user_session_ids(self, *, tenant_id: str, rows: list[_LogRow]) -> None:
        """Fill session IDs on this page only for end users of each log's source app in the admitted tenant.

        Workflow executions belong to the host app. Missing users retain their internal ID as a display fallback.
        """
        user_rows = [(row, (row["source"]["app_id"], row["end_user_id"])) for row in rows if row.get("end_user_id")]
        if not user_rows:
            return
        statement = select(EndUser.app_id, EndUser.id, EndUser.session_id).where(
            EndUser.tenant_id == tenant_id,
            sa.tuple_(EndUser.app_id, EndUser.id).in_({key for _, key in user_rows}),
        )
        session_ids = {
            (app_id, user_id): session_id for app_id, user_id, session_id in self._session.execute(statement)
        }
        for row, key in user_rows:
            row["end_user_session_id"] = session_ids.get(key)

    def count_export_logs(self, *, app: App, agent_id: str, params: AgentLogQueryParams) -> AgentLogExportCounts | None:
        """Count scoped logs and matching rows in SQL, or return None on timeout.

        The caller owns the admitted Agent's App and closes this read session.
        A WebApp message contributes one row. A Workflow node execution
        contributes one log and one row, as in the Agent log detail.
        """
        selected = self.matching_export_logs(app=app, agent_id=agent_id, params=params)
        if selected is None:
            return AgentLogExportCounts(log_count=0, row_count=0)
        logs = (
            select(func.count().label("row_count"))
            .select_from(selected)
            .group_by(selected.c.source, selected.c.log_id)
            .subquery()
        )
        counts = execute_log_export_count(
            self._session, select(func.count(), func.coalesce(func.sum(logs.c.row_count), 0)).select_from(logs)
        )
        if counts is None:
            return None
        return AgentLogExportCounts(log_count=int(counts[0]), row_count=int(counts[1]))

    def matching_export_logs(self, *, app: App, agent_id: str, params: AgentLogQueryParams) -> Subquery | None:
        """Select distinct source, log, row IDs and timestamps within the admitted Agent and filters.

        Return None when no selected source addresses this Agent. The caller owns the read session.
        """
        sources = tuple(normalize_agent_log_export_source(source) for source in params.sources)
        source_filters = self._resolve_callers(app, agent_id, self.resolve_source_filters(sources))
        workflow_app = aliased(App)
        matches = [
            self._select_webapp_log_rows(
                app=app, agent_id=agent_id, params=params, source_filter=source_filter
            ).with_only_columns(
                sa.literal("webapp").label("source"),
                Conversation.id.label("log_id"),
                Message.id.label("row_id"),
                Message.created_at.label("created_at"),
            )
            for source_filter in source_filters
            if source_filter.kind in {"all", "webapp"} and source_filter.app_id in {None, app.id}
        ]
        matches.extend(
            self._select_workflow_log_rows(
                app=app, agent_id=agent_id, workflow_app=workflow_app, params=params, source_filter=source_filter
            ).with_only_columns(
                sa.literal("workflow").label("source"),
                WorkflowNodeExecutionModel.id.label("log_id"),
                WorkflowNodeExecutionModel.id.label("row_id"),
                WorkflowNodeExecutionModel.created_at.label("created_at"),
            )
            for source_filter in source_filters
            if source_filter.kind in {"all", "workflow"}
        )
        if not matches:
            return None
        if len(matches) == 1:
            return matches[0].subquery()
        # Only selectors of the same source kind can overlap.
        overlapping_sources = len(source_filters) > len({source_filter.kind for source_filter in source_filters})
        combine = sa.union if overlapping_sources else sa.union_all
        return combine(*matches).subquery()

    def read_export_webapp_rows(self, *, app: App, row_ids: tuple[str, ...]) -> list[AgentLogExportRow]:
        """Read a bounded batch for the admitted App, taking at most one end-user feedback per message."""
        if not row_ids:
            return []
        feedback_id = (
            select(MessageFeedback.id)
            .where(
                MessageFeedback.message_id == Message.id,
                MessageFeedback.app_id == app.id,
                MessageFeedback.from_source == FeedbackFromSource.USER,
            )
            .order_by(MessageFeedback.updated_at.desc(), MessageFeedback.id.desc())
            .limit(1)
            .correlate(Message)
            .scalar_subquery()
        )
        statement = (
            select(
                Message,
                func.coalesce(
                    func.nullif(EndUser.session_id, ""),
                    sa.cast(Conversation.from_end_user_id, sa.String),
                ),
                Conversation.from_account_id,
                MessageFeedback.rating,
                MessageFeedback.content,
            )
            .select_from(Message)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .outerjoin(EndUser, and_(EndUser.id == Conversation.from_end_user_id, EndUser.tenant_id == app.tenant_id))
            .outerjoin(MessageFeedback, MessageFeedback.id == feedback_id)
            .where(Message.id.in_(row_ids), Message.app_id == app.id, Conversation.app_id == app.id)
            .options(
                load_only(
                    Message.id,
                    Message.conversation_id,
                    Message.created_at,
                    Message.query,
                    Message.answer,
                    Message.status,
                    Message.error,
                )
            )
            .order_by(Message.created_at, Message.id)
        )
        return [
            AgentLogExportRow(
                source=AgentLogExportSource.WEB_APP,
                end_user_id=end_user_id,
                account_id=account_id,
                conversation_id=message.conversation_id,
                message_id=message.id,
                created_at=message.created_at,
                user_input=message.query,
                app_response=message.answer,
                status=self._message_status(message),
                feedback_rating=rating.value if rating is not None else None,
                feedback_content=content,
            )
            for message, end_user_id, account_id, rating, content in self._session.execute(statement)
        ]

    def read_export_workflow_rows(
        self, *, app: App, agent_id: str, row_ids: tuple[str, ...]
    ) -> list[AgentLogExportRow]:
        """Read selected executions still bound to the Agent and render their logged question and answer."""
        if not row_ids:
            return []
        node = WorkflowNodeExecutionModel
        end_user_role = node.created_by_role.in_(_WORKFLOW_END_USER_ROLES)
        statement = (
            self._select_workflow_log_rows(
                app=app,
                agent_id=agent_id,
                workflow_app=aliased(App),
                params=AgentLogQueryParams(),
                source_filter=AgentSourceFilter(kind="all"),
            )
            .with_only_columns(
                node.id,
                node.created_at,
                node.title,
                node.inputs,
                node.outputs,
                node.status,
                sa.case(
                    (
                        end_user_role,
                        func.coalesce(func.nullif(EndUser.session_id, ""), sa.cast(node.created_by, sa.String)),
                    )
                ),
                sa.case((node.created_by_role == CreatorUserRole.ACCOUNT, node.created_by)),
            )
            .outerjoin(EndUser, and_(end_user_role, EndUser.id == node.created_by, EndUser.tenant_id == app.tenant_id))
            .where(node.id.in_(row_ids))
            .order_by(node.created_at, node.id)
        )
        return [
            AgentLogExportRow(
                source=AgentLogExportSource.WORKFLOW,
                end_user_id=end_user_id,
                account_id=account_id,
                conversation_id=node_id,
                message_id=node_id,
                created_at=created_at,
                user_input=self._workflow_node_query(self._json_mapping(inputs), fallback=title),
                app_response=self._workflow_node_answer(self._json_mapping(outputs)),
                status=self._workflow_node_status(status),
                feedback_rating=None,
                feedback_content=None,
            )
            for node_id, created_at, title, inputs, outputs, status, end_user_id, account_id in self._session.execute(
                statement
            )
        ]

    def search_log_identities(self, *, app: App, agent_id: str, keyword: str) -> tuple[ConsoleLogIdentity, ...]:
        """Find matching end users and workspace accounts with logs in the admitted Agent's sources."""
        params = AgentLogQueryParams()
        source_filter = AgentSourceFilter(kind="all")
        webapp_logs = self._select_webapp_log_rows(
            app=app, params=params, source_filter=source_filter
        ).with_only_columns(Conversation.id)
        workflow_logs = self._select_workflow_log_rows(
            app=app, agent_id=agent_id, workflow_app=aliased(App), params=params, source_filter=source_filter
        ).with_only_columns(WorkflowNodeExecutionModel.id)
        return search_log_identities(
            self._session,
            tenant_id=app.tenant_id,
            keyword=keyword,
            end_user_visible=or_(
                webapp_logs.where(Conversation.from_end_user_id == EndUser.id).correlate(EndUser).exists(),
                workflow_logs.where(
                    WorkflowNodeExecutionModel.created_by_role.in_(_WORKFLOW_END_USER_ROLES),
                    WorkflowNodeExecutionModel.created_by == EndUser.id,
                )
                .correlate(EndUser)
                .exists(),
            ),
            visible_account_ids=sa.union(
                webapp_logs.with_only_columns(Conversation.from_account_id).where(
                    Conversation.from_account_id.is_not(None)
                ),
                workflow_logs.with_only_columns(WorkflowNodeExecutionModel.created_by).where(
                    WorkflowNodeExecutionModel.created_by_role == CreatorUserRole.ACCOUNT,
                    WorkflowNodeExecutionModel.created_by.is_not(None),
                ),
            ),
        )

    def list_log_messages(
        self, *, app: App, agent_id: str, conversation_id: str, params: AgentLogQueryParams
    ) -> AgentLogMessagePage:
        """Read one page for the admitted runtime App, batching feedback, tool activity and files only for its messages.

        Workflow executions do not contribute invocation sources or trigger read receipts.
        Invalid selectors raise ValueError before the caller can mark the page read.
        """
        rows, total = self._message_page(app=app, agent_id=agent_id, conversation_id=conversation_id, params=params)
        messages = [row for row in rows if isinstance(row, Message)]
        message_ids = [message.id for message in messages]
        feedbacks = self._list_message_feedbacks(app=app, messages=messages)
        thoughts = self._list_agent_thoughts(app=app, conversation_id=conversation_id, message_ids=message_ids)
        files = self._list_message_files(app=app, conversation_id=conversation_id, message_ids=message_ids)
        return AgentLogMessagePage(
            agent_id=agent_id,
            app_id=app.id,
            conversation_id=conversation_id,
            webapp_sources=frozenset(
                # The scoped page admits a missing invocation only for a verified incoming Call.
                message.invoke_from.value if message.invoke_from is not None else "agent_call"
                for message in messages
            ),
            data=tuple(
                self._webapp_message(
                    row,
                    feedbacks.get(row.id, ()),
                    thoughts.get(row.id, ()),
                    files.get(row.id, ()),
                )
                if isinstance(row, Message)
                else self._workflow_message(row, process_data=row.load_full_process_data(self._session, storage))
                for row in rows
            ),
            page=params.page,
            limit=params.limit,
            total=total,
            has_more=params.page * params.limit < total,
        )

    def _message_page(
        self, *, app: App, agent_id: str, conversation_id: str, params: AgentLogQueryParams
    ) -> tuple[list[Message | WorkflowNodeExecutionModel], int]:
        """Match each source once within the admitted App or the Agent's bound Workflow executions.

        An execution ID is also its log ID, so at most one Workflow row can
        match a detail request. For a shared message ID the last matching
        selector wins, with Workflow taking precedence within "all".
        """
        sources = [
            source
            for source in self._log_source_filters(app, agent_id, params.sources)
            if source.kind != "webapp" or source.app_id in {None, app.id}
        ]
        if not sources:
            return [], 0

        webapp = self._owned_messages(app).with_only_columns(Message).where(Conversation.id == conversation_id)
        webapp = self._apply_message_filters(webapp, params=params)
        webapp_sources: list[sa.ColumnElement[bool]] = []
        workflow_sources: list[sa.ColumnElement[bool]] = []
        for source in dict.fromkeys(reversed(sources)):
            if source.kind in {"all", "workflow"}:
                match = self._workflow_source_condition(source)
                if webapp_sources:
                    collision = webapp.where(Message.id == conversation_id, or_(*webapp_sources))
                    match = and_(match, ~collision.exists())
                workflow_sources.append(match)
            if source.kind in {"all", "webapp"}:
                webapp_sources.append(self._message_source_condition(app=app, agent_id=agent_id, source_filter=source))

        execution = None
        if workflow_sources:
            node = self._select_workflow_log_rows(
                app=app,
                agent_id=agent_id,
                workflow_app=aliased(App),
                params=params,
                source_filter=AgentSourceFilter(kind="workflow"),
            ).where(WorkflowNodeExecutionModel.id == conversation_id, or_(*workflow_sources))
            node = WorkflowNodeExecutionModel.preload_offload_data_and_files(node)
            execution = self._session.scalar(node.limit(1))

        if not webapp_sources:
            return ([execution] if execution is not None and params.page == 1 else []), int(execution is not None)

        return self._page_webapp_messages(webapp.where(or_(*webapp_sources)), execution, params)

    def _page_webapp_messages(
        self, webapp: Select[tuple[Message]], execution: WorkflowNodeExecutionModel | None, params: AgentLogQueryParams
    ) -> tuple[list[Message | WorkflowNodeExecutionModel], int]:
        """Page a filtered conversation, reserving a slot for a matching execution if present.

        Count preceding messages in the same aggregate as the total. An execution
        before the page shifts the offset by one, and one on the page uses one
        slot. Neither case requires fetching any off-page WebApp messages.
        """
        ascending = params.sort_order == "asc"
        timestamp = Message.created_at if params.sort_by == "created_at" else Message.updated_at
        # Console sorts by the serialized second, then by ID, even for subsecond writes.
        postgres = self._session.get_bind().dialect.name == "postgresql"
        second = func.date_trunc("second", timestamp) if postgres else func.substr(timestamp, 1, 19)
        offset = (params.page - 1) * params.limit
        limit = params.limit
        insertion = None
        if execution is None:
            message_count = self._session.scalar(webapp.with_only_columns(func.count(Message.id))) or 0
        else:
            webapp = webapp.where(Message.id != execution.id)
            time = (
                execution.created_at
                if params.sort_by == "created_at"
                else execution.finished_at or execution.created_at
            )
            pivot = ensure_naive_utc(time).replace(microsecond=0)
            key = sa.tuple_(second, Message.id)
            boundary = (pivot if postgres else pivot.isoformat(sep=" "), execution.id)
            before = key < boundary if ascending else key > boundary
            message_count, position = self._session.execute(
                webapp.with_only_columns(func.count(Message.id), func.count(sa.case((before, 1))))
            ).one()
            if position < offset:
                offset -= 1
            elif position < offset + limit:
                insertion = position - offset
                limit -= 1

        rows: list[Message | WorkflowNodeExecutionModel] = []
        if limit and offset < message_count:
            order = sa.asc if ascending else sa.desc
            # Skip the full prompt JSON, model configuration and other unused payloads.
            columns = load_only(
                Message.id,
                Message.conversation_id,
                Message.query,
                Message.answer,
                Message.status,
                Message.error,
                Message.message_metadata,
                Message.invoke_from,
                Message.from_end_user_id,
                Message.from_account_id,
                Message.message_tokens,
                Message.answer_tokens,
                Message.total_price,
                Message.currency,
                Message.provider_response_latency,
                Message.created_at,
                Message.updated_at,
                raiseload=True,
            )
            stmt = webapp.options(columns).order_by(order(second), order(Message.id)).offset(offset).limit(limit)
            rows.extend(self._session.scalars(stmt))
        if insertion is not None and execution is not None:
            rows.insert(insertion, execution)
        return rows, message_count + int(execution is not None)

    def _list_agent_thoughts(
        self, *, app: App, conversation_id: str, message_ids: Sequence[str]
    ) -> dict[str, list[MessageAgentThoughtRecord]]:
        """Detach thoughts for this admitted page in one owner-scoped SQL query.

        Requires identifiers from already filtered page messages. The joins
        recheck App, tenant and conversation ownership even for stale or invalid
        identifiers. Results are ordered by thought position and ID; no ORM
        objects or raw tool metadata escape the repository session.
        """
        if not message_ids:
            return {}
        statement = (
            select(MessageAgentThought)
            .join(Message, Message.id == MessageAgentThought.message_id)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .join(App, App.id == Message.app_id)
            .where(
                App.id == app.id,
                App.tenant_id == app.tenant_id,
                Conversation.id == conversation_id,
                Conversation.app_id == app.id,
                Message.conversation_id == conversation_id,
                Message.app_id == app.id,
                Message.id.in_(message_ids),
            )
            .order_by(MessageAgentThought.message_id, MessageAgentThought.position, MessageAgentThought.id)
        )
        grouped: dict[str, list[MessageAgentThoughtRecord]] = {}
        for thought in self._session.scalars(statement):
            grouped.setdefault(thought.message_id, []).append(snapshot_agent_thought(thought))
        return grouped

    def _list_message_files(
        self, *, app: App, conversation_id: str, message_ids: Sequence[str]
    ) -> dict[str, list[MessageFileRecord]]:
        """Detach authorized message attachments in owner-scoped batch SQL queries without remote I/O."""
        if not message_ids:
            return {}
        statement = (
            select(MessageFile)
            .join(Message, Message.id == MessageFile.message_id)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .join(App, App.id == Message.app_id)
            .where(
                App.id == app.id,
                App.tenant_id == app.tenant_id,
                Conversation.id == conversation_id,
                Conversation.app_id == app.id,
                Message.conversation_id == conversation_id,
                Message.app_id == app.id,
                Message.id.in_(message_ids),
            )
            .order_by(MessageFile.created_at.asc(), MessageFile.id.asc())
        )
        message_files = self._session.scalars(statement).all()
        if not message_files:
            return {}
        upload_ids = {
            file.upload_file_id
            for file in message_files
            if file.transfer_method in (FileTransferMethod.LOCAL_FILE, FileTransferMethod.REMOTE_URL)
            and file.upload_file_id
        }
        tool_ids = {
            file.id: file.upload_file_id or (file.url.rsplit("/", 1)[-1].split(".")[0] if file.url else None)
            for file in message_files
            if file.transfer_method == FileTransferMethod.TOOL_FILE
        }
        valid_tool_ids = {tool_id for tool_id in tool_ids.values() if tool_id}
        access = DatabaseFileAccessController()
        uploads = (
            {
                file.id: file
                for file in self._session.scalars(
                    access.apply_upload_file_filters(
                        select(UploadFile).where(UploadFile.tenant_id == app.tenant_id, UploadFile.id.in_(upload_ids))
                    )
                ).all()
            }
            if upload_ids
            else {}
        )
        tools = (
            {
                file.id: file
                for file in self._session.scalars(
                    access.apply_tool_file_filters(
                        select(ToolFile).where(ToolFile.tenant_id == app.tenant_id, ToolFile.id.in_(valid_tool_ids))
                    )
                ).all()
            }
            if valid_tool_ids
            else {}
        )

        files: dict[str, list[MessageFileRecord]] = {}
        for message_file in message_files:
            record: UploadFile | ToolFile | None
            if message_file.transfer_method == FileTransferMethod.TOOL_FILE:
                tool_id = tool_ids.get(message_file.id)
                record = tools.get(tool_id) if tool_id else None
            else:
                record = uploads.get(message_file.upload_file_id) if message_file.upload_file_id else None
            if record is None and not (
                message_file.transfer_method == FileTransferMethod.REMOTE_URL
                and not message_file.upload_file_id
                and message_file.url
            ):
                # Missing or foreign-tenant records must never produce signed URLs.
                continue
            files.setdefault(message_file.message_id, []).append(self._serialize_message_file(message_file, record))
        return files

    @classmethod
    def _serialize_message_file(
        cls, message_file: MessageFile, record: UploadFile | ToolFile | None
    ) -> MessageFileRecord:
        """Serialize stored attachments without remote I/O or per-file database reads."""
        mime_type: str | None
        transfer_method = message_file.transfer_method
        if isinstance(record, ToolFile):
            filename, mime_type, size = record.name, record.mimetype, record.size
            extension = (
                PurePosixPath(filename).suffix.lower()
                or (mimetypes.guess_extension(mime_type) if mime_type else None)
                or PurePosixPath(record.file_key).suffix.lower()
                or ".bin"
            )
            remote_url = record.original_url
        elif isinstance(record, UploadFile):
            filename, mime_type, size = record.name, record.mime_type, record.size
            extension = "." + record.extension
            # Persisted uploads are local files even when originally fetched from a URL.
            transfer_method = FileTransferMethod.LOCAL_FILE
            remote_url = record.source_url
        else:
            remote_url = message_file.url
            filename = unquote(PurePosixPath(urlsplit(remote_url or "").path).name)
            mime_type = mimetypes.guess_type(filename)[0]
            extension, size = PurePosixPath(filename).suffix.lower(), -1
        file = File(
            file_id=message_file.id,
            file_type=message_file.type,
            transfer_method=transfer_method,
            filename=filename,
            extension=extension,
            mime_type=mime_type,
            size=size,
            remote_url=remote_url,
            reference=build_file_reference(record_id=record.id) if record else None,
        )
        serialized = file.to_dict()
        return MessageFileRecord(
            id=message_file.id,
            filename=filename,
            type=str(serialized["type"]),
            url=serialized.get("url"),
            mime_type=mime_type,
            size=size,
            transfer_method=cls._enum_value(message_file.transfer_method),
            belongs_to=cls._enum_value(message_file.belongs_to) if message_file.belongs_to is not None else None,
            upload_file_id=record.id if record else None,
        )

    def list_log_sources(self, *, app: App, agent_id: str) -> dict[str, Any]:
        webapp = self._serialize_webapp_source(app)
        # Keep webapp:<app> intact for old links and row-to-message navigation.
        # The picker has an explicit direct-only selector instead.
        webapp_sources = [{**webapp, "id": f"direct:{app.id}"}]
        for key, display in self._caller_rows(app, agent_id).items():
            webapp_sources.append(
                {
                    **webapp,
                    "id": _caller_source_id(app.tenant_id, agent_id, key),
                    "app_name": display.name,
                    "app_icon_type": display.icon_type,
                    "app_icon": display.icon,
                    "app_icon_background": display.icon_background,
                }
            )
        workflow_sources = self._list_workflow_sources(app=app, agent_id=agent_id)
        return {
            "data": [*webapp_sources, *workflow_sources],
            "groups": [
                {"type": "webapp", "label": "WEBAPP", "sources": webapp_sources},
                {"type": "workflow", "label": "WORKFLOW", "sources": workflow_sources},
            ],
        }

    def _list_webapp_conversation_logs(
        self, *, app: App, agent_id: str, params: AgentLogQueryParams, source_filter: AgentSourceFilter
    ) -> list[_LogRow]:
        """Count matching messages but classify the conversation independently of search and source filters."""
        delegated = self._delegated(app, agent_id)
        stmt = (
            self._select_webapp_log_rows(app=app, agent_id=agent_id, params=params, source_filter=source_filter)
            .add_columns(
                func.count(Message.id).label("message_count"),
                delegated.label("is_sub_agent"),
                func.max(Message.created_at).label("created_at"),
                func.max(Message.updated_at).label("updated_at"),
                func.sum(sa.case((Message.status == MessageStatus.PAUSED, 1), else_=0)).label("paused_count"),
                func.sum(
                    sa.case((or_(Message.error.is_not(None), Message.status == MessageStatus.ERROR), 1), else_=0)
                ).label("failed_count"),
            )
            .group_by(Conversation.id)
        )
        rows = list(self._session.execute(stmt).all())
        feedback_rates = self._list_conversation_feedback_rates(
            app=app,
            conversation_ids=[row[0].id for row in rows],
        )
        return [
            self._serialize_conversation_log(
                conversation=row[0],
                message_count=row.message_count,
                is_sub_agent=row.is_sub_agent,
                paused_count=row.paused_count,
                failed_count=row.failed_count,
                source=self._serialize_webapp_source(app),
                created_at=row.created_at,
                updated_at=row.updated_at,
                user_rate=feedback_rates.get(row[0].id, {}).get("user_rate"),
                operation_rate=feedback_rates.get(row[0].id, {}).get("operation_rate"),
            )
            for row in rows
        ]

    def _complete_delegated_titles(self, *, app: App, agent_id: str, rows: list[_LogRow]) -> None:
        """Resolve long or legacy titles in one page-scoped read of verified first Calls.

        The conversation column is bounded. A later message may have matched
        the filters, but its task must never replace the initial title.
        """
        pending = {
            row["conversation_id"]: row
            for row in rows
            if row["is_sub_agent"]
            and (row["title"] == "Agent Call context" or len(row["title"]) == CALL_CONVERSATION_NAME_LIMIT)
        }
        if not pending:
            return
        for row in pending.values():
            if row["title"] == "Agent Call context":
                row["title"] = ""
        stmt = (
            select(Conversation.id, AgentCall.log_input)
            .join(AgentCall, AgentCall.context_id == Conversation.id)
            .join(Message, (Message.id == AgentCall.id) & (Message.conversation_id == Conversation.id))
            .where(
                Conversation.id.in_(pending),
                Conversation.app_id == app.id,
                Conversation.is_deleted.is_(False),
                Message.app_id == app.id,
                Message.invoke_from.is_(None),
                AgentCall.tenant_id == app.tenant_id,
                AgentCall.target_kind == TargetKind.DIFY,
                AgentCall.target_id == agent_id,
                AgentCall.previous_call_id.is_(None),
            )
        )
        for conversation_id, log_input in self._session.execute(stmt):
            if title := call_task_title(log_input):
                pending[conversation_id]["title"] = title

    @staticmethod
    def _incoming_calls(app: App, agent_id: str) -> Select[tuple[str]]:
        """Scope candidate Calls to the admitted target and outer conversation. Readers must match the message ID."""
        return select(AgentCall.id).where(
            AgentCall.tenant_id == app.tenant_id,
            AgentCall.target_kind == TargetKind.DIFY,
            AgentCall.target_id == agent_id,
            AgentCall.context_id == Conversation.id,
            Conversation.is_deleted.is_(False),
        )

    @classmethod
    def _delegated(cls, app: App, agent_id: str, caller_ids: tuple[str, ...] | None = None) -> sa.sql.expression.Exists:
        """Verify the incoming terminal independently of the current search and time filters."""
        terminal = aliased(Message)
        incoming = (
            cls._incoming_calls(app, agent_id)
            .join(terminal, terminal.id == AgentCall.id)
            .where(terminal.app_id == app.id, terminal.conversation_id == Conversation.id)
        )
        if caller_ids is not None:
            incoming = incoming.join(AgentCallContext, AgentCallContext.id == AgentCall.context_id).where(
                AgentCallContext.tenant_id == app.tenant_id,
                AgentCallContext.target_kind == TargetKind.DIFY,
                AgentCallContext.target_id == agent_id,
                AgentCallContext.parent_agent_id.in_(caller_ids),
            )
        return incoming.correlate(Conversation).exists()

    def _caller_rows(self, app: App, agent_id: str) -> dict[str, _CallerDisplay]:
        """Return visible immediate callers of verified target conversations, without exposing their IDs."""
        if self._visible_callers == frozenset():
            return {}
        statement = (
            select(Agent.id, Agent.name, Agent.icon_type, Agent.icon, Agent.icon_background)
            .select_from(AgentCallContext)
            .join(Conversation, Conversation.id == AgentCallContext.id)
            .join(Agent, Agent.id == AgentCallContext.parent_agent_id)
            .where(
                Conversation.app_id == app.id,
                self._delegated(app, agent_id),
                AgentCallContext.tenant_id == app.tenant_id,
                AgentCallContext.target_id == agent_id,
                AgentCallContext.target_kind == TargetKind.DIFY,
                Agent.tenant_id == app.tenant_id,
                Agent.agent_kind == AgentKind.DIFY_AGENT,
                Agent.status == AgentStatus.ACTIVE,
                Agent.archived_at.is_(None),
            )
            .distinct()
            .order_by(Agent.name, Agent.id)
        )
        if self._visible_callers is not None:
            statement = statement.where(Agent.id.in_(self._visible_callers))
        return _caller_display_rows(self._session, app.tenant_id, self._session.execute(statement).tuples().all())

    @staticmethod
    def _owned_messages(app: App) -> Select[tuple[Conversation]]:
        """Join messages to their conversation, requiring both records to belong to the admitted runtime App."""
        return (
            select(Conversation)
            .select_from(Conversation)
            .join(Message, Message.conversation_id == Conversation.id)
            .where(Message.app_id == app.id, Conversation.app_id == app.id)
        )

    @classmethod
    def _message_source_condition(
        cls, *, app: App, agent_id: str | None, source_filter: AgentSourceFilter
    ) -> sa.ColumnElement[bool]:
        """Constrain an owned conversation and its messages before grouping, counting or paging.

        A missing invocation is visible only for the exact terminal message of an incoming Call.
        Identity searches pass no Agent and retain the direct-source rules.
        """
        if source_filter.app_id is not None and source_filter.app_id != app.id:
            return sa.false()
        if source_filter.invoke_from is not None:
            return Message.invoke_from == source_filter.invoke_from
        visible = Message.invoke_from != InvokeFrom.DEBUGGER
        if agent_id is not None:
            incoming = (
                cls._incoming_calls(app, agent_id).where(AgentCall.id == Message.id).correlate(Conversation, Message)
            )
            visible = or_(visible, and_(Message.invoke_from.is_(None), incoming.exists()))
        if source_filter.direct_only and agent_id is not None:
            return and_(visible, ~cls._delegated(app, agent_id))
        if source_filter.caller_ids is not None:
            if not agent_id or not source_filter.caller_ids:
                return sa.false()
            return and_(visible, cls._delegated(app, agent_id, source_filter.caller_ids))
        return visible

    def _select_webapp_log_rows(
        self, *, app: App, params: AgentLogQueryParams, source_filter: AgentSourceFilter, agent_id: str | None = None
    ) -> Select[tuple[Conversation]]:
        """Select owned messages matching identity and search filters before grouping or counting."""
        statement = self._owned_messages(app).where(
            self._message_source_condition(app=app, agent_id=agent_id, source_filter=source_filter)
        )
        identities = []
        if params.end_user_ids:
            identities.append(Conversation.from_end_user_id.in_(params.end_user_ids))
        if params.account_ids:
            identities.append(Conversation.from_account_id.in_(params.account_ids))
        if identities:
            statement = statement.where(or_(*identities))
        return self._apply_observability_filters(statement, params=params)

    def _list_workflow_conversation_logs(
        self, *, app: App, agent_id: str, params: AgentLogQueryParams, source_filter: AgentSourceFilter
    ) -> list[_LogRow]:
        workflow_app = aliased(App)
        stmt = self._select_workflow_log_rows(
            app=app, agent_id=agent_id, workflow_app=workflow_app, params=params, source_filter=source_filter
        ).with_only_columns(
            WorkflowNodeExecutionModel.id.label("node_execution_id"),
            WorkflowNodeExecutionModel.title.label("node_title"),
            WorkflowNodeExecutionModel.status.label("node_status"),
            WorkflowNodeExecutionModel.created_by_role.label("node_created_by_role"),
            WorkflowNodeExecutionModel.created_by.label("node_created_by"),
            WorkflowNodeExecutionModel.created_at.label("node_created_at"),
            WorkflowNodeExecutionModel.finished_at.label("node_finished_at"),
            workflow_app,
            WorkflowAgentNodeBinding.workflow_id,
            WorkflowAgentNodeBinding.workflow_version,
            WorkflowAgentNodeBinding.node_id,
        )
        rows = list(self._session.execute(stmt).all())
        return [
            self._serialize_workflow_execution_log(
                node_execution_id=row.node_execution_id,
                title=row.node_title,
                status=row.node_status,
                created_by_role=row.node_created_by_role,
                created_by=row.node_created_by,
                created_at=row.node_created_at,
                finished_at=row.node_finished_at,
                source=self._serialize_workflow_source(
                    app=row[7],
                    workflow_id=row.workflow_id,
                    workflow_version=row.workflow_version,
                    node_id=row.node_id,
                ),
            )
            for row in rows
        ]

    def _select_workflow_log_rows(
        self,
        *,
        app: App,
        agent_id: str,
        workflow_app: type[App],
        params: AgentLogQueryParams,
        source_filter: AgentSourceFilter,
    ) -> Select[tuple[WorkflowNodeExecutionModel]]:
        """Select node executions bound to the admitted Agent in the same workspace."""
        statement = (
            select(WorkflowNodeExecutionModel)
            .select_from(WorkflowNodeExecutionModel)
            .join(WorkflowRun, WorkflowRun.id == WorkflowNodeExecutionModel.workflow_run_id)
            .join(
                WorkflowAgentNodeBinding,
                and_(
                    WorkflowAgentNodeBinding.tenant_id == app.tenant_id,
                    WorkflowAgentNodeBinding.agent_id == agent_id,
                    self._workflow_node_binding_condition(),
                ),
            )
            .join(
                workflow_app,
                and_(workflow_app.id == WorkflowAgentNodeBinding.app_id, workflow_app.tenant_id == app.tenant_id),
            )
            .where(WorkflowNodeExecutionModel.tenant_id == app.tenant_id)
        )
        identities = []
        if params.end_user_ids:
            identities.append(
                and_(
                    WorkflowNodeExecutionModel.created_by_role.in_(_WORKFLOW_END_USER_ROLES),
                    WorkflowNodeExecutionModel.created_by.in_(params.end_user_ids),
                )
            )
        if params.account_ids:
            identities.append(
                and_(
                    WorkflowNodeExecutionModel.created_by_role == CreatorUserRole.ACCOUNT,
                    WorkflowNodeExecutionModel.created_by.in_(params.account_ids),
                )
            )
        if identities:
            statement = statement.where(or_(*identities))
        statement = self._apply_workflow_node_filters(statement, params=params, workflow_app=workflow_app)
        return statement.where(self._workflow_source_condition(source_filter))

    def _list_message_feedbacks(self, *, app: App, messages: Sequence[Message]) -> dict[str, list[MessageFeedback]]:
        message_ids = [message.id for message in messages]
        if not message_ids:
            return {}

        stmt = (
            select(MessageFeedback)
            .where(
                MessageFeedback.app_id == app.id,
                MessageFeedback.message_id.in_(message_ids),
                MessageFeedback.from_source.in_((FeedbackFromSource.USER, FeedbackFromSource.ADMIN)),
            )
            .order_by(MessageFeedback.created_at.asc(), MessageFeedback.id.asc())
        )
        feedbacks_by_message: dict[str, list[MessageFeedback]] = {}
        for feedback in self._session.scalars(stmt).all():
            feedbacks_by_message.setdefault(feedback.message_id, []).append(feedback)
        return feedbacks_by_message

    def _list_conversation_feedback_rates(
        self, *, app: App, conversation_ids: Sequence[str]
    ) -> dict[str, dict[str, float]]:
        if not conversation_ids:
            return {}

        stmt = (
            select(
                MessageFeedback.conversation_id,
                MessageFeedback.from_source,
                func.sum(sa.case((MessageFeedback.rating == FeedbackRating.LIKE, 1), else_=0)).label("like_count"),
                func.count(MessageFeedback.id).label("total_count"),
            )
            .where(
                MessageFeedback.app_id == app.id,
                MessageFeedback.conversation_id.in_(conversation_ids),
                MessageFeedback.from_source.in_((FeedbackFromSource.USER, FeedbackFromSource.ADMIN)),
            )
            .group_by(MessageFeedback.conversation_id, MessageFeedback.from_source)
        )
        rates: dict[str, dict[str, float]] = {}
        for row in self._session.execute(stmt).all():
            rate = self._positive_feedback_rate(like_count=row.like_count, total_count=row.total_count)
            if rate is not None:
                source = self._enum_value(row.from_source)
                rate_key = "user_rate" if source == FeedbackFromSource.USER.value else "operation_rate"
                rates.setdefault(row.conversation_id, {})[rate_key] = rate
        return rates

    @staticmethod
    def _positive_feedback_rate(*, like_count: int | None, total_count: int | None) -> float | None:
        total = int(total_count or 0)
        if total == 0:
            return None
        return int(like_count or 0) / total

    def _workflow_node_binding_condition(self, *, statistics: bool = False) -> sa.ColumnElement[bool]:
        """Resolve source ownership independently of a Tool's outer lifecycle run."""
        node = aliased(WorkflowNodeExecutionModel, name="wne") if statistics else WorkflowNodeExecutionModel
        binding = aliased(WorkflowAgentNodeBinding, name="wanb") if statistics else WorkflowAgentNodeBinding
        run = aliased(WorkflowRun, name="wr") if statistics else WorkflowRun
        process_data_json = func.nullif(node.process_data, "")
        if self._session.get_bind().dialect.name == "sqlite":
            binding_id = func.json_extract(process_data_json, f"$.{WORKFLOW_AGENT_BINDING_ID_KEY}")
        else:
            binding_id = sa.cast(process_data_json, sa.JSON)[WORKFLOW_AGENT_BINDING_ID_KEY].as_string()

        node_table = "wne" if statistics else WorkflowNodeExecutionModel.__tablename__
        source_version = (
            select(Workflow.version)
            .where(
                Workflow.id == sa.literal_column(f"{node_table}.workflow_id"),
                Workflow.app_id == sa.literal_column(f"{node_table}.app_id"),
                Workflow.tenant_id == sa.literal_column(f"{node_table}.tenant_id"),
            )
            .scalar_subquery()
        )
        old_binding = aliased(WorkflowAgentNodeBinding, name="old_binding")
        single_binding_version = (
            select(func.min(old_binding.workflow_version))
            .where(
                old_binding.tenant_id == sa.literal_column(f"{node_table}.tenant_id"),
                old_binding.app_id == sa.literal_column(f"{node_table}.app_id"),
                old_binding.workflow_id == sa.literal_column(f"{node_table}.workflow_id"),
                old_binding.node_id == sa.literal_column(f"{node_table}.node_id"),
            )
            .having(func.count() == 1)
            .scalar_subquery()
        )
        is_tool = node.triggered_from == WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL
        # Old Tool rows may outlive their source Workflow. A sole source binding
        # is still unambiguous; never choose among versions using the caller run.
        old_version = sa.case((is_tool, func.coalesce(source_version, single_binding_version)), else_=run.version)
        return and_(
            node.tenant_id == run.tenant_id,
            binding.tenant_id == node.tenant_id,
            binding.app_id == node.app_id,
            binding.workflow_id == node.workflow_id,
            binding.node_id == node.node_id,
            or_(is_tool, and_(node.app_id == run.app_id, node.workflow_id == run.workflow_id)),
            or_(
                sa.cast(binding.id, sa.String) == binding_id,
                and_(binding_id.is_(None), binding.workflow_version == old_version),
            ),
        )

    def _statistics_workflow_node_binding_join_sql(self) -> str:
        # Reuse the log/detail owner predicate in both raw-SQL statistics queries.
        return str(
            self._workflow_node_binding_condition(statistics=True).compile(
                dialect=self._session.get_bind().dialect,
                compile_kwargs={"literal_binds": True},
            )
        )

    def _list_workflow_sources(self, *, app: App, agent_id: str) -> list[dict[str, Any]]:
        workflow_app = aliased(App)
        stmt = (
            select(workflow_app)
            .select_from(WorkflowAgentNodeBinding)
            .join(workflow_app, workflow_app.id == WorkflowAgentNodeBinding.app_id)
            .where(WorkflowAgentNodeBinding.tenant_id == app.tenant_id, WorkflowAgentNodeBinding.agent_id == agent_id)
            .order_by(workflow_app.name.asc(), workflow_app.id.asc())
        )
        rows = self._session.execute(stmt).all()
        deduped: dict[str, dict[str, Any]] = {}
        for row in rows:
            source_app = row[0]
            deduped[source_app.id] = self._serialize_workflow_app_source(app=source_app)
        return list(deduped.values())

    @classmethod
    def _apply_observability_filters(cls, stmt, *, params: AgentLogQueryParams):
        """Apply message filters and conversation title search to a source-scoped list query."""
        stmt = cls._apply_message_filters(stmt, params=params, include_keyword=False)
        if params.keyword:
            escaped_keyword = escape_like_pattern(params.keyword)
            pattern = f"%{escaped_keyword}%"
            stmt = stmt.where(
                or_(
                    Message.query.ilike(pattern, escape="\\"),
                    Message.answer.ilike(pattern, escape="\\"),
                    Conversation.name.ilike(pattern, escape="\\"),
                )
            )
        return stmt

    @classmethod
    def _apply_message_filters(cls, stmt, *, params: AgentLogQueryParams, include_keyword: bool = True):
        """Apply the shared time, status and optional text filters to an already scoped message query."""
        if params.start:
            stmt = stmt.where(Message.created_at >= ensure_naive_utc(params.start))
        if params.end:
            stmt = stmt.where(Message.created_at < ensure_naive_utc(params.end))
        if include_keyword and params.keyword:
            escaped_keyword = escape_like_pattern(params.keyword)
            pattern = f"%{escaped_keyword}%"
            stmt = stmt.where(
                or_(
                    Message.query.ilike(pattern, escape="\\"),
                    Message.answer.ilike(pattern, escape="\\"),
                )
            )
        if params.statuses:
            stmt = cls._apply_status_filter(stmt, params.statuses)
        return stmt

    @classmethod
    def _apply_workflow_node_filters(cls, stmt, *, params: AgentLogQueryParams, workflow_app):
        if params.start:
            stmt = stmt.where(WorkflowNodeExecutionModel.created_at >= ensure_naive_utc(params.start))
        if params.end:
            stmt = stmt.where(WorkflowNodeExecutionModel.created_at < ensure_naive_utc(params.end))
        if params.keyword:
            escaped_keyword = escape_like_pattern(params.keyword)
            pattern = f"%{escaped_keyword}%"
            stmt = stmt.where(
                or_(
                    WorkflowNodeExecutionModel.inputs.ilike(pattern, escape="\\"),
                    WorkflowNodeExecutionModel.outputs.ilike(pattern, escape="\\"),
                    WorkflowNodeExecutionModel.error.ilike(pattern, escape="\\"),
                    WorkflowNodeExecutionModel.title.ilike(pattern, escape="\\"),
                    workflow_app.name.ilike(pattern, escape="\\"),
                )
            )
        if params.statuses:
            stmt = cls._apply_workflow_node_status_filter(stmt, params.statuses)
        return stmt

    @staticmethod
    def _apply_workflow_node_status_filter(stmt, statuses: tuple[str, ...]):
        conditions = []
        for status in statuses:
            normalized = status.strip().lower()
            if normalized in {"success", "normal"}:
                conditions.append(WorkflowNodeExecutionModel.status == WorkflowNodeExecutionStatus.SUCCEEDED)
            elif normalized in {"failed", "error"}:
                conditions.append(
                    WorkflowNodeExecutionModel.status.in_(
                        (
                            WorkflowNodeExecutionStatus.FAILED,
                            WorkflowNodeExecutionStatus.EXCEPTION,
                            WorkflowNodeExecutionStatus.STOPPED,
                        )
                    )
                )
            elif normalized == "paused":
                conditions.append(
                    WorkflowNodeExecutionModel.status.in_(
                        (
                            WorkflowNodeExecutionStatus.PAUSED,
                            WorkflowNodeExecutionStatus.PENDING,
                            WorkflowNodeExecutionStatus.RUNNING,
                            WorkflowNodeExecutionStatus.RETRY,
                        )
                    )
                )
            else:
                raise ValueError(f"Unsupported status: {status}")
        if not conditions:
            return stmt
        return stmt.where(or_(*conditions))

    @staticmethod
    def _workflow_source_condition(source_filter: AgentSourceFilter) -> sa.ColumnElement[bool]:
        """Constrain a bound execution to the requested App, workflow revision and node when supplied."""
        conditions = []
        if source_filter.app_id:
            conditions.append(WorkflowAgentNodeBinding.app_id == source_filter.app_id)
        if source_filter.workflow_id:
            conditions.append(WorkflowAgentNodeBinding.workflow_id == source_filter.workflow_id)
        if source_filter.workflow_version:
            conditions.append(WorkflowAgentNodeBinding.workflow_version == source_filter.workflow_version)
        if source_filter.node_id:
            conditions.append(WorkflowAgentNodeBinding.node_id == source_filter.node_id)
        return and_(sa.true(), *conditions)

    @staticmethod
    def _apply_status_filter(stmt, statuses: tuple[str, ...]):
        conditions = []
        for status in statuses:
            normalized = status.strip().lower()
            if normalized in {"success", "normal"}:
                conditions.append(and_(Message.error.is_(None), Message.status == MessageStatus.NORMAL))
            elif normalized in {"failed", "error"}:
                conditions.append(or_(Message.error.is_not(None), Message.status == MessageStatus.ERROR))
            elif normalized == "paused":
                conditions.append(Message.status == MessageStatus.PAUSED)
            else:
                raise ValueError(f"Unsupported status: {status}")
        if not conditions:
            return stmt
        return stmt.where(or_(*conditions))

    @classmethod
    def _serialize_conversation_log(
        cls,
        *,
        conversation: Conversation,
        message_count: int,
        is_sub_agent: bool,
        paused_count: int,
        failed_count: int,
        source: _LogSource,
        created_at: datetime | None,
        updated_at: datetime | None,
        user_rate: float | None,
        operation_rate: float | None,
    ) -> _LogRow:
        """Project an owned conversation with its stored initiator IDs for the log list."""
        return {
            "id": conversation.id,
            "conversation_id": conversation.id,
            "title": conversation.name,
            "end_user_id": conversation.from_end_user_id,
            "account_id": conversation.from_account_id,
            "message_count": int(message_count or 0),
            "is_sub_agent": is_sub_agent,
            "user_rate": user_rate,
            "operation_rate": operation_rate,
            "unread": conversation.read_at is None,
            "source": source,
            "status": cls._conversation_status(paused_count=paused_count, failed_count=failed_count),
            "created_at": to_timestamp(created_at or conversation.created_at),
            "updated_at": to_timestamp(updated_at or conversation.updated_at),
        }

    @classmethod
    def _serialize_workflow_execution_log(
        cls,
        *,
        node_execution_id: str,
        title: str,
        status: object,
        created_by_role: object,
        created_by: str,
        created_at: datetime,
        finished_at: datetime | None,
        source: _LogSource,
    ) -> _LogRow:
        """Project an owned node execution with its creator ID in the matching identity field."""
        created_by_role_value = cls._enum_value(created_by_role)
        return {
            "id": node_execution_id,
            "conversation_id": node_execution_id,
            "is_sub_agent": False,
            "title": title,
            "end_user_id": created_by if created_by_role_value in _WORKFLOW_END_USER_ROLE_VALUES else None,
            "account_id": created_by if created_by_role_value == CreatorUserRole.ACCOUNT.value else None,
            "message_count": 1,
            "user_rate": None,
            "operation_rate": None,
            "unread": False,
            "source": source,
            "status": cls._workflow_node_status(status),
            "created_at": to_timestamp(created_at),
            "updated_at": to_timestamp(finished_at or created_at),
        }

    @classmethod
    def _workflow_thought_record(
        cls, *, execution_id: str, thought: Mapping[str, Any]
    ) -> MessageAgentThoughtRecord:
        created_at_raw = thought.get("created_at")
        created_at: datetime | None = None
        if isinstance(created_at_raw, datetime):
            created_at = created_at_raw
        elif isinstance(created_at_raw, (int, float)):
            created_at = datetime.fromtimestamp(created_at_raw, tz=UTC)
        raw_files = thought.get("files")
        files = [str(item) for item in raw_files] if isinstance(raw_files, list) else []
        chain_id = thought.get("chain_id") or thought.get("message_chain_id")
        return MessageAgentThoughtRecord(
            id=str(thought.get("id") or ""),
            message_id=execution_id,
            message_chain_id=str(chain_id) if chain_id is not None else None,
            position=cls._int_value(thought.get("position")),
            thought=thought.get("thought") if isinstance(thought.get("thought"), str) else None,
            answer=thought.get("answer") if isinstance(thought.get("answer"), str) else None,
            tool=thought.get("tool") if isinstance(thought.get("tool"), str) else None,
            tool_labels=thought.get("tool_labels") if thought.get("tool_labels") is not None else {},
            tool_input=thought.get("tool_input") if isinstance(thought.get("tool_input"), str) else None,
            created_at=created_at,
            observation=thought.get("observation") if isinstance(thought.get("observation"), str) else None,
            files=files,
        )

    @classmethod
    def _workflow_message(
        cls, node_execution: WorkflowNodeExecutionModel, *, process_data: Mapping[str, Any] | None = None
    ) -> AgentLogMessage:
        """Project a bound node execution as a single message, falling back to legacy usage metadata."""
        inputs = cls._json_mapping(node_execution.inputs)
        outputs = cls._json_mapping(node_execution.outputs)
        if process_data is None:
            process_data = cls._json_mapping(node_execution.process_data)
        raw_thoughts = process_data.get("agent_thoughts", [])
        agent_thoughts = [
            cls._workflow_thought_record(execution_id=node_execution.id, thought=thought)
            for thought in raw_thoughts
            if isinstance(thought, Mapping)
        ] if isinstance(raw_thoughts, list) else []
        agent_thoughts.sort(key=lambda thought: thought.position)
        metadata = cls._json_mapping(node_execution.execution_metadata)
        agent_log = cls._mapping_value(metadata, "agent_log")
        agent_backend = cls._mapping_value(agent_log, "agent_backend")
        usage = cls._mapping_value(agent_backend, "usage")

        prompt_tokens = cls._int_value(usage.get("prompt_tokens"))
        completion_tokens = cls._int_value(usage.get("completion_tokens"))
        total_tokens = cls._int_value(usage.get("total_tokens") or metadata.get("total_tokens"))
        if not total_tokens:
            total_tokens = prompt_tokens + completion_tokens
        created_by_role = cls._enum_value(node_execution.created_by_role)

        return AgentLogMessage(
            message_id=node_execution.id,
            conversation_id=node_execution.id,
            query=cls._workflow_node_query(inputs, fallback=node_execution.title),
            answer=cls._workflow_node_answer(outputs),
            status=cls._workflow_node_status(node_execution.status),
            error=node_execution.error,
            from_end_user_id=node_execution.created_by if created_by_role == CreatorUserRole.END_USER.value else None,
            from_account_id=node_execution.created_by if created_by_role == CreatorUserRole.ACCOUNT.value else None,
            feedback_enabled=False,
            feedbacks=(),
            agent_thoughts=tuple(agent_thoughts),
            message_files=(),
            message_tokens=prompt_tokens,
            answer_tokens=completion_tokens,
            total_tokens=total_tokens,
            total_price=str(usage.get("total_price") or metadata.get("total_price") or Decimal(0)),
            currency=str(usage.get("currency") or metadata.get("currency") or ""),
            latency=float(usage.get("latency") or node_execution.elapsed_time or 0),
            created_at=node_execution.created_at,
            updated_at=node_execution.finished_at or node_execution.created_at,
        )

    @staticmethod
    def _json_mapping(value: object) -> Mapping[str, Any]:
        if isinstance(value, Mapping):
            return value
        if not isinstance(value, str) or not value:
            return {}
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            return {}
        return parsed if isinstance(parsed, Mapping) else {}

    @staticmethod
    def _mapping_value(value: Mapping[str, Any], key: str) -> Mapping[str, Any]:
        nested = value.get(key)
        return nested if isinstance(nested, Mapping) else {}

    @staticmethod
    def _enum_value(value: object) -> str:
        return str(value.value) if isinstance(value, Enum) else str(value)

    @staticmethod
    def _int_value(value: object) -> int:
        if not isinstance(value, (str, int, float, Decimal)):
            return 0
        try:
            return int(value)
        except (TypeError, ValueError):
            return 0

    @classmethod
    def _workflow_node_query(cls, inputs: Mapping[str, Any], *, fallback: str) -> str:
        """Read task and context text from persisted runtime inputs in prompt order.

        File payloads are excluded; inputs without nonblank prompts return the fallback.
        """
        request_data = cls._mapping_value(inputs, "agent_backend_request")
        composition = cls._mapping_value(request_data, "composition")
        layers = composition.get("layers")
        prompts: list[str] = []
        if isinstance(layers, list):
            for layer_name, prompt_key in (
                ("workflow_node_job_prompt", "user"),
                ("workflow_user_prompt", "user"),
                ("user_prompt", "text"),
            ):
                for layer in layers:
                    if isinstance(layer, Mapping) and layer.get("name") == layer_name:
                        config = cls._mapping_value(layer, "config")
                        user_prompt = config.get(prompt_key)
                        if isinstance(user_prompt, str) and user_prompt.strip():
                            prompts.append(user_prompt.strip())
        return "\n\n".join(prompts) or fallback

    @staticmethod
    def _workflow_node_answer(outputs: Mapping[str, Any]) -> str:
        for key in ("output", "text", "answer"):
            value = outputs.get(key)
            if isinstance(value, str):
                return value
        return json.dumps(outputs, ensure_ascii=False) if outputs else ""

    @classmethod
    def _workflow_node_status(cls, status: object) -> str:
        value = cls._enum_value(status)
        if value in {
            WorkflowNodeExecutionStatus.FAILED.value,
            WorkflowNodeExecutionStatus.EXCEPTION.value,
            WorkflowNodeExecutionStatus.STOPPED.value,
        }:
            return "failed"
        if value in {
            WorkflowNodeExecutionStatus.PAUSED.value,
            WorkflowNodeExecutionStatus.PENDING.value,
            WorkflowNodeExecutionStatus.RUNNING.value,
            WorkflowNodeExecutionStatus.RETRY.value,
        }:
            return "paused"
        return "success"

    @staticmethod
    def _conversation_status(*, paused_count: int, failed_count: int) -> str:
        if paused_count:
            return "paused"
        if failed_count:
            return "failed"
        return "success"

    @staticmethod
    def _serialize_webapp_source(app: App) -> _LogSource:
        icon_type = app.icon_type.value if app.icon_type else None
        return {
            "id": f"webapp:{app.id}",
            "type": "webapp",
            "app_id": app.id,
            "app_name": app.name,
            "app_icon_type": icon_type,
            "app_icon": app.icon,
            "app_icon_background": app.icon_background,
            "workflow_id": None,
            "workflow_version": None,
            "node_id": None,
        }

    @staticmethod
    def _serialize_workflow_app_source(*, app: App) -> dict[str, Any]:
        """Serialize the app-level source used by log and monitoring filters."""
        icon_type = app.icon_type.value if app.icon_type else None
        return {
            "id": f"workflow:{app.id}",
            "type": "workflow",
            "app_id": app.id,
            "app_name": app.name,
            "app_icon_type": icon_type,
            "app_icon": app.icon,
            "app_icon_background": app.icon_background,
            "workflow_id": None,
            "workflow_version": None,
            "node_id": None,
        }

    @staticmethod
    def _serialize_workflow_source(
        *,
        app: App,
        workflow_id: str,
        workflow_version: str,
        node_id: str,
    ) -> _LogSource:
        icon_type = app.icon_type.value if app.icon_type else None
        return {
            "id": f"workflow:{app.id}:{workflow_id}:{workflow_version}:{node_id}",
            "type": "workflow",
            "app_id": app.id,
            "app_name": app.name,
            "app_icon_type": icon_type,
            "app_icon": app.icon,
            "app_icon_background": app.icon_background,
            "workflow_id": workflow_id,
            "workflow_version": workflow_version,
            "node_id": node_id,
        }

    def load_daily_statistics(
        self, *, app: App, agent_id: str, params: AgentStatisticsQueryParams
    ) -> AgentDailyStatistics:
        """Read the scoped sources in the caller's session, retaining separate aggregates for each local day."""
        (source_filter,) = self._resolve_callers(app, agent_id, [self.resolve_source_filter(params.source)])
        webapp: dict[str, AgentStatisticsAggregate] = {}
        workflow: dict[str, AgentStatisticsAggregate] = {}
        chatflow: dict[str, AgentStatisticsAggregate] = {}
        if source_filter.kind in {"all", "webapp"}:
            webapp = self._load_webapp_daily_statistics(
                app=app, agent_id=agent_id, params=params, source_filter=source_filter
            )
        if source_filter.kind in {"all", "workflow"}:
            workflow = self._load_workflow_daily_statistics(
                app=app, agent_id=agent_id, params=params, source_filter=source_filter
            )
            chatflow = self._load_workflow_chat_daily_context(
                app=app, agent_id=agent_id, params=params, source_filter=source_filter
            )
        return AgentDailyStatistics(
            webapp=MappingProxyType(webapp), workflow=MappingProxyType(workflow), chatflow=MappingProxyType(chatflow)
        )

    def _read_statistics_rows(
        self, statement: sa.Executable, args: Mapping[str, object]
    ) -> dict[str, AgentStatisticsAggregate]:
        """Normalize one row per local date, preserving the SQL date alias on Core and textual queries."""
        return {
            str(row.date): AgentStatisticsAggregate(
                message_count=int(row.message_count),
                conversation_count=int(row.conversation_count),
                end_user_count=int(row.end_user_count),
                token_count=int(row.token_count),
                total_price=Decimal(str(row.total_price or 0)),
                avg_latency=float(row.avg_latency),
                latency_sum=float(row.latency_sum),
                answer_tokens=int(row.answer_tokens),
                like_count=int(row.like_count),
            )
            for row in self._session.connection().execute(statement, args)
        }

    def _load_webapp_daily_statistics(
        self, *, app: App, agent_id: str, params: AgentStatisticsQueryParams, source_filter: AgentSourceFilter
    ) -> dict[str, AgentStatisticsAggregate]:
        converted_created_at = convert_datetime_to_date("m.created_at")
        message_scope = self._statistics_webapp_message_scope_sql(source_filter)
        message = aliased(Message, name="m")
        statement = (
            select(
                sa.text(f"{converted_created_at} AS date"),
                func.count(message.id).label("message_count"),
                func.count(func.distinct(message.conversation_id)).label("conversation_count"),
                func.count(func.distinct(message.from_end_user_id)).label("end_user_count"),
                func.coalesce(
                    func.sum(func.coalesce(message.message_tokens, 0) + func.coalesce(message.answer_tokens, 0)), 0
                ).label("token_count"),
                # Preserve the driver's aggregate precision like the Workflow reports. Applying
                # the per-message Numeric(10, 7) result processor here changes the public price string.
                sa.type_coerce(func.coalesce(func.sum(message.total_price), 0), sa.types.NullType()).label(
                    "total_price"
                ),
                func.coalesce(func.avg(message.provider_response_latency), 0).label("avg_latency"),
                func.coalesce(func.sum(message.provider_response_latency), 0).label("latency_sum"),
                func.coalesce(func.sum(message.answer_tokens), 0).label("answer_tokens"),
                func.count(MessageFeedback.id).label("like_count"),
            )
            .select_from(message)
            .outerjoin(
                MessageFeedback,
                and_(MessageFeedback.message_id == message.id, MessageFeedback.rating == FeedbackRating.LIKE),
            )
            .where(sa.text(message_scope))
            .group_by(sa.text("date"))
            .order_by(sa.text("date"))
        )
        args: dict[str, Any] = {"tz": params.timezone, "app_id": app.id}
        if source_filter.invoke_from is not None:
            args["source"] = source_filter.invoke_from
        if source_filter.direct_only or source_filter.caller_ids is not None:
            if source_filter.app_id not in (None, app.id):
                return {}
            selected = self._select_webapp_log_rows(
                app=app, agent_id=agent_id, params=AgentLogQueryParams(), source_filter=source_filter
            ).with_only_columns(Message.id)
            statement = statement.where(message.id.in_(selected))
        if params.start:
            statement = statement.where(message.created_at >= params.start)
        if params.end:
            statement = statement.where(message.created_at < params.end)
        return self._read_statistics_rows(statement, args)

    @staticmethod
    def _statistics_webapp_message_scope_sql(source_filter: AgentSourceFilter) -> str:
        app_scope = "m.app_id = :app_id"
        if source_filter.invoke_from is not None:
            app_scope += " AND m.invoke_from = :source"
        return app_scope

    def _load_workflow_daily_statistics(
        self,
        *,
        app: App,
        agent_id: str,
        params: AgentStatisticsQueryParams,
        source_filter: AgentSourceFilter,
    ) -> dict[str, AgentStatisticsAggregate]:
        converted_run_created_at = convert_datetime_to_date("aru.created_at")
        total_tokens = self._workflow_execution_metadata_numeric_sql(("total_tokens",), "BIGINT")
        nested_total_tokens = self._workflow_execution_metadata_numeric_sql(
            ("agent_log", "agent_backend", "usage", "total_tokens"), "BIGINT"
        )
        total_price = self._workflow_execution_metadata_numeric_sql(("total_price",), "DECIMAL(65, 30)")
        nested_total_price = self._workflow_execution_metadata_numeric_sql(
            ("agent_log", "agent_backend", "usage", "total_price"), "DECIMAL(65, 30)"
        )
        completion_tokens = self._workflow_execution_metadata_numeric_sql(
            ("agent_log", "agent_backend", "usage", "completion_tokens"), "BIGINT"
        )
        binding_filters = self._statistics_workflow_binding_filters_sql(source_filter)
        binding_join = self._statistics_workflow_node_binding_join_sql()
        run_date_filters = ""
        args: dict[str, Any] = {
            "tz": params.timezone,
            "tenant_id": app.tenant_id,
            "agent_id": agent_id,
            "chat_workflow_type": WorkflowType.CHAT,
            "end_user_role": CreatorUserRole.END_USER,
        }
        if source_filter.app_id:
            args["source_app_id"] = source_filter.app_id
        if source_filter.workflow_id:
            args["workflow_id"] = source_filter.workflow_id
        if source_filter.workflow_version:
            args["workflow_version"] = source_filter.workflow_version
        if source_filter.node_id:
            args["node_id"] = source_filter.node_id
        if params.start:
            run_date_filters += " AND wr.created_at >= :start"
            args["start"] = params.start
        if params.end:
            run_date_filters += " AND wr.created_at < :end"
            args["end"] = params.end

        run_query = f"""WITH agent_run_usage AS (
    SELECT
        wr.id,
        wr.created_by_role,
        wr.created_by,
        wr.created_at,
        COALESCE(SUM(COALESCE({total_tokens}, {nested_total_tokens}, 0)), 0) AS token_count,
        COALESCE(SUM(COALESCE({total_price}, {nested_total_price}, 0)), 0) AS total_price,
        COALESCE(SUM(COALESCE(wne.elapsed_time, 0)), 0) AS latency,
        COALESCE(SUM(COALESCE({completion_tokens}, 0)), 0) AS answer_tokens
    FROM workflow_runs wr
    JOIN workflow_node_executions wne
        ON wne.workflow_run_id = wr.id
    JOIN workflow_agent_node_bindings wanb
        ON {binding_join}
        AND wanb.agent_id = :agent_id
        {binding_filters}
    JOIN apps source_app ON source_app.id = wanb.app_id AND source_app.tenant_id = wr.tenant_id
    WHERE wr.tenant_id = :tenant_id AND wr.type != :chat_workflow_type{run_date_filters}
    GROUP BY wr.id, wr.created_by_role, wr.created_by, wr.created_at
)
SELECT
    {converted_run_created_at} AS date,
    COUNT(aru.id) AS message_count,
    COUNT(aru.id) AS conversation_count,
    COUNT(DISTINCT CASE
        WHEN aru.created_by_role = :end_user_role THEN aru.created_by
        ELSE NULL
    END) AS end_user_count,
    COALESCE(SUM(aru.token_count), 0) AS token_count,
    COALESCE(SUM(aru.total_price), 0) AS total_price,
    COALESCE(AVG(aru.latency), 0) AS avg_latency,
    COALESCE(SUM(aru.latency), 0) AS latency_sum,
    COALESCE(SUM(aru.answer_tokens), 0) AS answer_tokens,
    0 AS like_count
FROM agent_run_usage aru
GROUP BY date
ORDER BY date"""
        return self._read_statistics_rows(sa.text(run_query), args)

    def _load_workflow_chat_daily_context(
        self,
        *,
        app: App,
        agent_id: str,
        params: AgentStatisticsQueryParams,
        source_filter: AgentSourceFilter,
    ) -> dict[str, AgentStatisticsAggregate]:
        converted_created_at = convert_datetime_to_date("m.created_at")
        workflow_scope = self._statistics_workflow_message_scope_sql(source_filter)
        sql_query = f"""SELECT
    {converted_created_at} AS date,
    COUNT(m.id) AS message_count,
    COUNT(DISTINCT m.conversation_id) AS conversation_count,
    COUNT(DISTINCT m.from_end_user_id) AS end_user_count,
    COALESCE(SUM(COALESCE(m.message_tokens, 0) + COALESCE(m.answer_tokens, 0)), 0) AS token_count,
    COALESCE(SUM(COALESCE(m.total_price, 0)), 0) AS total_price,
    COALESCE(AVG(m.provider_response_latency), 0) AS avg_latency,
    COALESCE(SUM(m.provider_response_latency), 0) AS latency_sum,
    COALESCE(SUM(m.answer_tokens), 0) AS answer_tokens,
    COUNT(mf.id) AS like_count
FROM messages m
LEFT JOIN message_feedbacks mf
    ON mf.message_id = m.id AND mf.rating = 'like'
WHERE
    {workflow_scope}"""
        args: dict[str, Any] = {
            "tz": params.timezone,
            "tenant_id": app.tenant_id,
            "agent_id": agent_id,
            "chat_workflow_type": WorkflowType.CHAT,
        }
        if source_filter.app_id:
            args["source_app_id"] = source_filter.app_id
        if source_filter.workflow_id:
            args["workflow_id"] = source_filter.workflow_id
        if source_filter.workflow_version:
            args["workflow_version"] = source_filter.workflow_version
        if source_filter.node_id:
            args["node_id"] = source_filter.node_id
        if params.start:
            sql_query += " AND m.created_at >= :start"
            args["start"] = params.start
        if params.end:
            sql_query += " AND m.created_at < :end"
            args["end"] = params.end
        sql_query += " GROUP BY date ORDER BY date"

        return self._read_statistics_rows(sa.text(sql_query), args)

    @staticmethod
    def _statistics_workflow_binding_filters_sql(source_filter: AgentSourceFilter) -> str:
        workflow_binding_filters = []
        if source_filter.app_id:
            workflow_binding_filters.append("wanb.app_id = :source_app_id")
        if source_filter.workflow_id:
            workflow_binding_filters.append("wanb.workflow_id = :workflow_id")
        if source_filter.workflow_version:
            workflow_binding_filters.append("wanb.workflow_version = :workflow_version")
        if source_filter.node_id:
            workflow_binding_filters.append("wanb.node_id = :node_id")
        return f"AND {' AND '.join(workflow_binding_filters)}" if workflow_binding_filters else ""

    def _statistics_workflow_message_scope_sql(self, source_filter: AgentSourceFilter) -> str:
        binding_filters = self._statistics_workflow_binding_filters_sql(source_filter)
        binding_join = self._statistics_workflow_node_binding_join_sql()
        return f"""m.workflow_run_id IS NOT NULL
        AND EXISTS (
            SELECT 1
            FROM workflow_runs wr
            JOIN workflow_node_executions wne
                ON wne.workflow_run_id = wr.id
            JOIN workflow_agent_node_bindings wanb
                ON {binding_join}
                AND wanb.agent_id = :agent_id
                {binding_filters}
            JOIN apps source_app ON source_app.id = wanb.app_id AND source_app.tenant_id = wr.tenant_id
            WHERE wr.id = m.workflow_run_id
                AND wr.app_id = m.app_id
                AND wr.tenant_id = :tenant_id
                AND wr.type = :chat_workflow_type
        )"""

    @staticmethod
    def _workflow_execution_metadata_numeric_sql(path: tuple[str, ...], numeric_type: str) -> str:
        if dify_config.DB_TYPE == "postgresql":
            json_path = ",".join(path)
            value = f"CAST(wne.execution_metadata AS JSONB) #>> '{{{json_path}}}'"
            return f"CAST(NULLIF({value}, '') AS {numeric_type})"
        if dify_config.DB_TYPE in {"mysql", "oceanbase", "seekdb"}:
            json_path = "$." + ".".join(path)
            mysql_numeric_type = "UNSIGNED" if numeric_type == "BIGINT" else numeric_type
            value = f"JSON_UNQUOTE(JSON_EXTRACT(wne.execution_metadata, '{json_path}'))"
            return f"CAST(NULLIF(NULLIF({value}, ''), 'null') AS {mysql_numeric_type})"
        raise NotImplementedError(f"Unsupported database type: {dify_config.DB_TYPE}")


class SQLAlchemyAgentObservabilityRepository:
    """Query detached Agent observability data and persist read receipts in the admitted workspace."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        visible_agent_ids: Callable[[RequestContext], set[str] | None],
    ) -> None:
        self._session_factory = session_factory
        self._visible_agent_ids = visible_agent_ids

    @contextmanager
    def _runtime(self, context: RequestContext, agent_id: str) -> Generator[tuple[Session, App]]:
        """Resolve the tenant's runtime App and close the session after its query."""
        with self._session_factory() as session:
            target = resolve_agent_runtime_app(session, tenant_id=context.active_workspace_id, agent_id=agent_id)
            if target is None:
                raise AgentObservabilityNotFoundError
            _, app = target
            yield session, app

    @staticmethod
    def _require_existing_runtime_app(session: Session, *, tenant_id: str, agent_id: str) -> App:
        """Find the Agent's runtime App in the workspace or raise if either is unavailable."""
        target = find_existing_agent_runtime_app(session, tenant_id=tenant_id, agent_id=agent_id)
        if target is None:
            raise AgentObservabilityNotFoundError
        _, app = target
        return app

    @contextmanager
    def _existing_runtime(self, *, tenant_id: str, agent_id: str) -> Generator[tuple[Session, App]]:
        """Resolve an existing runtime App in the supplied workspace without provisioning state."""
        with self._session_factory() as session:
            app = self._require_existing_runtime_app(session, tenant_id=tenant_id, agent_id=agent_id)
            yield session, app

    @staticmethod
    def _timezone(session: Session, context: RequestContext) -> str:
        """Read the admitted account's timezone, falling back to UTC for an unset value."""
        account = session.get(Account, context.account_id)
        return (account.timezone if account is not None else None) or "UTC"

    @classmethod
    def _log_params(cls, session: Session, context: RequestContext, query: AgentLogQuery) -> AgentLogQueryParams:
        """Interpret local date bounds in the admitted account's timezone."""
        start, end = parse_time_range(query.start, query.end, cls._timezone(session, context))
        return AgentLogQueryParams(
            page=query.page,
            limit=query.limit,
            keyword=query.keyword,
            statuses=query.statuses,
            sources=query.sources,
            end_user_ids=query.end_user_ids,
            account_ids=query.account_ids,
            sort_by=query.sort_by,
            sort_order=query.sort_order,
            start=start,
            end=end,
        )

    def list_logs(self, context: RequestContext, agent_id: str, query: AgentLogQuery) -> dict[str, object]:
        """Label admitted delegations without changing their message filters or log owner.

        Only display fields follow the caller. An unavailable caller gets a neutral
        label and no icon, so the target never appears to have delegated to itself.
        """
        visible = self._filter_visibility(context, query.sources)
        with self._runtime(context, agent_id) as (session, app):
            page = AgentObservabilityQueries(session, visible_callers=visible).list_logs(
                app=app, agent_id=agent_id, params=self._log_params(session, context, query)
            )
        delegated = {row["conversation_id"]: row for row in page["data"] if row["is_sub_agent"]}
        if delegated:
            callers = self._caller_displays(context, agent_id, tuple(delegated))
            for conversation_id, row in delegated.items():
                caller = callers.get(conversation_id)
                row["caller_agent_name"] = caller.name if caller else None
                row["source"].update(
                    app_name=caller.name if caller else "—",
                    app_icon_type=caller.icon_type.value if caller and caller.icon_type else None,
                    app_icon=caller.icon if caller else None,
                    app_icon_background=caller.icon_background if caller else None,
                )
        return dict(page)

    def _caller_displays(
        self, context: RequestContext, agent_id: str, conversation_ids: tuple[str, ...]
    ) -> dict[str, _CallerDisplay]:
        """Resolve visible callers on this page only. Fail closed if visibility is unknown.

        Each child conversation uses its context ID. The context pins the immediate
        caller across continuations, even when the root Agent or Workflow differs.
        """
        visible = self.visible_caller_ids(context)
        if visible is not None and not visible:
            return {}
        statement = (
            select(AgentCallContext.id, Agent.name, Agent.icon_type, Agent.icon, Agent.icon_background)
            .join(
                Agent,
                and_(Agent.tenant_id == AgentCallContext.tenant_id, Agent.id == AgentCallContext.parent_agent_id),
            )
            .where(
                AgentCallContext.tenant_id == context.active_workspace_id,
                AgentCallContext.target_kind == TargetKind.DIFY,
                AgentCallContext.target_id == agent_id,
                AgentCallContext.id.in_(conversation_ids),
                Agent.agent_kind == AgentKind.DIFY_AGENT,
                Agent.status == AgentStatus.ACTIVE,
                Agent.archived_at.is_(None),
            )
        )
        if visible is not None:
            statement = statement.where(Agent.id.in_(visible))
        with self._session_factory() as session:
            return _caller_display_rows(session, context.active_workspace_id, session.execute(statement).tuples().all())

    def visible_caller_ids(self, context: RequestContext) -> frozenset[str] | None:
        """Resolve the current directory scope outside all transactions. Treat failure as no visibility."""
        try:
            visible = self._visible_agent_ids(context)
        except Exception:
            logger.warning("Could not establish Agent visibility for delegated conversation labels")
            return frozenset()
        return None if visible is None else frozenset(visible)

    def _filter_visibility(self, context: RequestContext, sources: tuple[str, ...]) -> frozenset[str] | None:
        """Avoid a visibility lookup unless the explicit filter requires it."""
        return (
            self.visible_caller_ids(context)
            if any(s.strip().lower().startswith("caller:") for s in sources)
            else frozenset()
        )

    def count_export_logs(
        self, context: RequestContext, agent_id: str, query: AgentLogExportQuery
    ) -> AgentLogExportCounts | None:
        """Count the admitted Agent's existing runtime logs without provisioning a backing App."""
        visible = self._filter_visibility(context, query.sources)
        with self._existing_runtime(tenant_id=context.active_workspace_id, agent_id=agent_id) as (session, app):
            return AgentObservabilityQueries(session, visible_callers=visible).count_export_logs(
                app=app,
                agent_id=agent_id,
                params=self._export_log_params(self._export_log_filters(session, context, query)),
            )

    def resolve_log_export_filters(
        self, context: RequestContext, agent_id: str, query: AgentLogExportQuery
    ) -> AgentLogExportFilters:
        """Check Agent ownership and resolve supplied source and time filters before saving a task."""
        visible = self._filter_visibility(context, query.sources)
        with self._existing_runtime(tenant_id=context.active_workspace_id, agent_id=agent_id) as (session, app):
            filters = AgentObservabilityQueries.resolve_source_filters(query.sources)
            requested = {f.caller_source for f in filters if f.kind == "caller"}
            if requested:
                callers = AgentObservabilityQueries(session, visible_callers=visible)._caller_rows(app, agent_id)
                if not requested.issubset({_caller_source_id(app.tenant_id, agent_id, key) for key in callers}):
                    raise ValueError("Unsupported Agent log source.")
            return self._export_log_filters(session, context, query)

    def get_log_export_target_name(self, context: RequestContext, agent_id: str) -> str:
        """Verify the admitted Agent and runtime App and return the export target's name."""
        with self._session_factory() as session:
            return self._require_existing_runtime_app(
                session, tenant_id=context.active_workspace_id, agent_id=agent_id
            ).name

    def get_log_export_workspace_id(self, agent_id: str) -> str:
        """Resolve the operator's Agent target to its stored workspace without creating a backing App."""
        with self._session_factory() as session:
            tenant_id = session.scalar(select(Agent.tenant_id).where(Agent.id == agent_id))
            if tenant_id is None:
                raise AgentObservabilityNotFoundError
            return tenant_id

    @classmethod
    def _export_log_filters(
        cls, session: Session, context: RequestContext, query: AgentLogExportQuery
    ) -> AgentLogExportFilters:
        """Convert admitted account-local times to UTC for preview and task creation."""
        start, end = parse_time_range(query.start, query.end, cls._timezone(session, context))
        return AgentLogExportFilters(
            sources=query.sources,
            end_user_ids=query.end_user_ids,
            account_ids=query.account_ids,
            start=start,
            end=end,
        )

    @staticmethod
    def _export_log_params(filters: AgentLogExportFilters) -> AgentLogQueryParams:
        """Use the same resolved filters when counting and exporting matching rows."""
        return AgentLogQueryParams(
            sources=filters.sources,
            end_user_ids=filters.end_user_ids,
            account_ids=filters.account_ids,
            start=filters.start,
            end=filters.end,
        )

    def iter_export_rows(
        self, *, tenant_id: str, agent_id: str, filters: AgentLogExportFilters
    ) -> Generator[AgentLogExportRow]:
        """Stage matching IDs in timestamp order and yield detached log rows in bounded read batches.

        Retry eligible standby failures before writing rows from the staged selection or batch.
        Stop if the runtime App changes after staging. Rows removed before a batch read are omitted.
        """
        with TemporaryFile(mode="w+t", encoding="utf-8") as id_file:
            app_id = read_log_export_with_retry(
                self._session_factory,
                agent_id,
                "ids",
                partial(
                    self._stage_export_ids, tenant_id=tenant_id, agent_id=agent_id, filters=filters, output=id_file
                ),
                export_kind="agent",
            )
            id_file.seek(0)
            selected_ids = (line.rstrip("\n").split("\t", 1) for line in id_file)
            for batch in batched(selected_ids, _LOG_EXPORT_BATCH_SIZE, strict=False):
                webapp_ids = tuple(row_id for source, row_id in batch if source == "webapp")
                workflow_ids = tuple(row_id for source, row_id in batch if source == "workflow")
                rows_by_source = read_log_export_with_retry(
                    self._session_factory,
                    agent_id,
                    "rows",
                    partial(
                        self._read_export_batch,
                        tenant_id=tenant_id,
                        agent_id=agent_id,
                        app_id=app_id,
                        webapp_ids=webapp_ids,
                        workflow_ids=workflow_ids,
                    ),
                    export_kind="agent",
                )
                yield from (row for source, row_id in batch if (row := rows_by_source[source].get(row_id)) is not None)

    def _stage_export_ids(
        self, session: Session, *, tenant_id: str, agent_id: str, filters: AgentLogExportFilters, output: TextIO
    ) -> str:
        """Replace the scratch selection with matching IDs and return the scoped runtime App ID."""
        app = self._require_existing_runtime_app(session, tenant_id=tenant_id, agent_id=agent_id)
        output.seek(0)
        output.truncate()
        # Export admission has validated these selectors for the operator. The worker
        # rechecks the target, active callers and conversation ownership, never exporting parent data.
        selected = AgentObservabilityQueries(session, visible_callers=None).matching_export_logs(
            app=app, agent_id=agent_id, params=self._export_log_params(filters)
        )
        if selected is not None:
            statement = (
                select(selected.c.source, selected.c.row_id)
                .order_by(selected.c.created_at, selected.c.source, selected.c.row_id)
                .execution_options(yield_per=1000)
            )
            with session.execute(statement) as result:
                output.writelines(f"{source}\t{row_id}\n" for source, row_id in result)
        return app.id

    def _read_export_batch(
        self,
        session: Session,
        *,
        tenant_id: str,
        agent_id: str,
        app_id: str,
        webapp_ids: tuple[str, ...],
        workflow_ids: tuple[str, ...],
    ) -> dict[str, dict[str, AgentLogExportRow]]:
        """Materialize the staged batch within the original runtime App, or raise if it changed."""
        app = self._require_existing_runtime_app(session, tenant_id=tenant_id, agent_id=agent_id)
        if app.id != app_id:
            raise AgentObservabilityNotFoundError
        queries = AgentObservabilityQueries(session)
        return {
            "webapp": {row.message_id: row for row in queries.read_export_webapp_rows(app=app, row_ids=webapp_ids)},
            "workflow": {
                row.message_id: row
                for row in queries.read_export_workflow_rows(app=app, agent_id=agent_id, row_ids=workflow_ids)
            },
        }

    def search_log_identities(
        self, context: RequestContext, agent_id: str, *, keyword: str
    ) -> tuple[ConsoleLogIdentity, ...]:
        """Search the admitted Agent's visible log identities and return detached options."""
        with self._existing_runtime(tenant_id=context.active_workspace_id, agent_id=agent_id) as (session, app):
            return AgentObservabilityQueries(session).search_log_identities(app=app, agent_id=agent_id, keyword=keyword)

    def list_log_messages(
        self, context: RequestContext, agent_id: str, conversation_id: str, query: AgentLogQuery
    ) -> AgentLogMessagePage:
        """Return the admitted Agent's detached page after closing the query session without marking it read."""
        visible = self._filter_visibility(context, query.sources)
        with self._runtime(context, agent_id) as (session, app):
            return AgentObservabilityQueries(session, visible_callers=visible).list_log_messages(
                app=app,
                agent_id=agent_id,
                conversation_id=conversation_id,
                params=self._log_params(session, context, query),
            )

    def mark_log_read(self, context: RequestContext, *, agent_id: str, app_id: str, conversation_id: str) -> None:
        """Reject a missing or rebound runtime App before conditionally recording the first read in one transaction."""
        with self._session_factory.begin() as session:
            app = self._require_existing_runtime_app(session, tenant_id=context.active_workspace_id, agent_id=agent_id)
            if app.id != app_id:
                raise AgentObservabilityNotFoundError
            mark_conversation_read(
                session=session, app_id=app.id, conversation_id=conversation_id, account_id=context.account_id
            )

    def list_log_sources(self, context: RequestContext, agent_id: str) -> dict[str, object]:
        """Return available sources after closing their database session."""
        visible = self.visible_caller_ids(context)
        with self._runtime(context, agent_id) as (session, app):
            return AgentObservabilityQueries(session, visible_callers=visible).list_log_sources(
                app=app, agent_id=agent_id
            )

    def read_daily_statistics(
        self, context: RequestContext, agent_id: str, query: AgentStatisticsQuery
    ) -> AgentDailyStatistics:
        """Resolve the admitted runtime and local time range, then close the session before returning the rows."""
        visible = self._filter_visibility(context, (query.source or "",))
        with self._runtime(context, agent_id) as (session, app):
            timezone = self._timezone(session, context)
            start, end = parse_time_range(query.start, query.end, timezone)
            return AgentObservabilityQueries(session, visible_callers=visible).load_daily_statistics(
                app=app,
                agent_id=agent_id,
                params=AgentStatisticsQueryParams(source=query.source, start=start, end=end, timezone=timezone),
            )
