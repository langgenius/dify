"""Database adapter that supplies model selections to the model-usage inventory.

The inventory needs every workflow version a workspace can run: the app's draft
and the version referenced by ``apps.workflow_id``. Published versions are kept
as separate ``workflows`` rows after every release, so selecting by tenant alone
would mix historical releases into the answer and report models that are no
longer live anywhere.

Two kinds of source are read, because a workspace keeps its model selections in
two different places:

- Workflow-canvas app types (``workflow`` and ``advanced-chat``) keep their
  models inside ``workflows.graph``, with a draft row and a live published row.
- App types without a workflow (``chat``, ``completion``, and the legacy
  ``agent-chat`` app) keep their single model in ``app_model_configs.model``.
  They have no draft and no release step, so the adapter reports them with no
  workflow scope and an empty graph.

RAG pipelines store a graph on the same table but are edited elsewhere, and an
inventory row that cannot link back to the editor it names would be a dead end,
so they are not scanned.

Invariants owned here:

- Every returned source belongs to the requested tenant. The owner is part of
  the SQL predicate, not a post-filter.
- A workflow source is either the app's one draft workflow or the published
  workflow the app currently references; older published versions are never
  returned.
- An app-level source carries the most recently updated ``app_model_configs``
  row of that app, so a repeated save never duplicates the app in the inventory.
- A malformed graph, environment-variable, or model-config document yields an
  empty mapping rather than an exception. One corrupt app must not make the
  workspace-wide inventory unavailable; the app simply contributes no
  references.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any, override

import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from models.model import App, AppMode, AppModelConfig
from models.workflow import Workflow
from services.model_usage_query_service import (
    WorkflowScope,
    WorkflowSource,
    WorkflowSourceQuery,
)


class ModelUsageQueryRepository(WorkflowSourceQuery):
    """Read workflow graphs for the model-usage inventory without retaining a session.

    Every statement is filtered by the complete owner chain (tenant, then app)
    inside SQL, so a caller cannot widen the read by passing a broader filter.
    """

    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @override
    def list_workflow_sources(self, *, tenant_id: str) -> Sequence[WorkflowSource]:
        """Return every model-bearing source of the tenant's apps.

        Precondition: ``tenant_id`` identifies an existing workspace; no
        existence check is performed because a missing workspace simply has no
        apps.
        Postcondition: a workflow-canvas app contributes at most two sources
        (its draft row and the published row ``apps.workflow_id`` references),
        and an app type without a workflow contributes at most one source
        carrying its app-level model configuration with no workflow scope. Rows
        whose payload cannot be decoded still produce a source with an empty
        mapping, so the caller can count the app without trusting the document.
        """

        with self._session_factory() as session:
            workflow_rows = session.execute(_workflow_statement(tenant_id=tenant_id)).all()
            app_model_rows = session.execute(_app_model_statement(tenant_id=tenant_id)).all()
        return tuple(_source_from_row(row) for row in workflow_rows) + tuple(
            _source_from_app_model_row(row) for row in app_model_rows
        )


def _workflow_statement(*, tenant_id: str) -> sa.Select[Any]:
    """Select the draft and live published workflow of every canvas app."""

    return (
        sa.select(
            App.id.label("app_id"),
            App.name.label("app_name"),
            App.mode.label("app_mode"),
            App.icon_type,
            App.icon,
            App.icon_background,
            App.maintainer,
            Workflow.version,
            Workflow.graph,
            Workflow._environment_variables.label("environment_variables"),
        )
        .join(Workflow, Workflow.app_id == App.id)
        .where(
            App.tenant_id == tenant_id,
            App.mode.in_((AppMode.WORKFLOW, AppMode.ADVANCED_CHAT)),
            sa.or_(
                Workflow.version == Workflow.VERSION_DRAFT,
                Workflow.id == App.workflow_id,
            ),
        )
        .order_by(App.name, App.id, Workflow.version)
    )


def _app_model_statement(*, tenant_id: str) -> sa.Select[Any]:
    """Select the live model configuration of every app without a workflow."""

    return (
        sa.select(
            App.id.label("app_id"),
            App.name.label("app_name"),
            App.mode.label("app_mode"),
            App.icon_type,
            App.icon,
            App.icon_background,
            App.maintainer,
            AppModelConfig.model.label("app_model"),
        )
        .join(AppModelConfig, AppModelConfig.app_id == App.id)
        .where(
            App.tenant_id == tenant_id,
            App.mode.in_((AppMode.CHAT, AppMode.COMPLETION, AppMode.AGENT_CHAT)),
        )
        .distinct(App.id)
        .order_by(App.id, AppModelConfig.updated_at.desc())
    )


def _source_from_row(row: Any) -> WorkflowSource:
    """Map one joined app/workflow row to a :class:`WorkflowSource`."""

    version = str(row.version)
    return WorkflowSource(
        app_id=str(row.app_id),
        app_name=str(row.app_name),
        app_mode=str(row.app_mode),
        icon_type=_optional_text(row.icon_type),
        icon=_optional_text(row.icon),
        icon_background=_optional_text(row.icon_background),
        maintainer=_optional_text(row.maintainer),
        scope=WorkflowScope.DRAFT if version == Workflow.VERSION_DRAFT else WorkflowScope.PUBLISHED,
        graph=_decode_object(row.graph),
        environment_variables=_decode_object(row.environment_variables),
    )


def _source_from_app_model_row(row: Any) -> WorkflowSource:
    """Map one joined app/model-config row to a scope-less :class:`WorkflowSource`."""

    return WorkflowSource(
        app_id=str(row.app_id),
        app_name=str(row.app_name),
        app_mode=str(row.app_mode),
        icon_type=_optional_text(row.icon_type),
        icon=_optional_text(row.icon),
        icon_background=_optional_text(row.icon_background),
        maintainer=_optional_text(row.maintainer),
        scope=None,
        graph={},
        environment_variables={},
        app_model=_decode_object(row.app_model),
    )


def _decode_object(raw: object) -> Mapping[str, Any]:
    """Decode a persisted JSON object, returning ``{}`` for anything unusable.

    Postcondition: the result is a mapping and never raises. Arrays, scalars, and
    invalid JSON all degrade to an empty mapping because the inventory reads
    mappings by key only.
    """

    if not isinstance(raw, str) or not raw.strip():
        return {}
    try:
        decoded = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return decoded if isinstance(decoded, dict) else {}


def _optional_text(value: object) -> str | None:
    """Return the string form of a nullable column, or ``None``."""

    return None if value is None else str(value)
