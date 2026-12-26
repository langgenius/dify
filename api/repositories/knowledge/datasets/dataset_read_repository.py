"""Explicit reads for knowledge models within the caller's transaction.

These query functions are shared by repositories and existing transaction owners;
they never create, commit, or close a session and perform no external I/O.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, TypedDict
from uuid import UUID

import sqlalchemy as sa
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import Select, func, select, tuple_
from sqlalchemy.orm import InstrumentedAttribute, Session

from enums.account import TenantAccountRole
from enums.creator import CreatorUserRole
from enums.knowledge import QueryType
from enums.vector_store import VectorType
from graphon.model_runtime.entities.model_entities import ModelType
from libs.helper import escape_like_pattern
from libs.pagination import paginate_query
from models.account import Account, TenantAccountJoin
from models.dataset import (
    AppDatasetJoin,
    Dataset,
    DatasetAutoDisableLog,
    DatasetCollectionBinding,
    DatasetKeywordTable,
    DatasetMetadata,
    DatasetPermission,
    DatasetProcessRule,
    DatasetQuery,
    Document,
    ExternalKnowledgeApis,
    ExternalKnowledgeBindings,
    Pipeline,
    Whitelist,
)
from models.enums import DatasetQuerySource, PermissionEnum, ProcessRuleMode
from models.model import App, Tag, TagBinding, UploadFile
from models.provider import TenantDefaultModel
from services.knowledge.embedding.contracts import VectorTarget
from services.knowledge.entities.datasets import DatasetDetailRecord
from services.knowledge.entities.read_results import IndexingStatusRecord, QueryContent

_DEFAULT_PROCESS_RULES: dict[str, Any] = {
    "pre_processing_rules": [
        {"id": "remove_extra_spaces", "enabled": True},
        {"id": "remove_urls_emails", "enabled": False},
    ],
    "segmentation": {"delimiter": "\n", "max_tokens": 1024, "chunk_overlap": 50},
}


def resolve_dataset_vector_type(
    dataset: Dataset | VectorTarget, *, session: Session, vector_store: str | None, whitelist_enabled: bool
) -> str:
    """Read routing state in the caller's session using the supplied store and whitelist settings.

    A persisted dataset route takes precedence. Raise ValueError if no backend resolves.
    """

    vector_type = vector_store
    if dataset.index_struct_dict:
        vector_type = dataset.index_struct_dict["type"]
    elif whitelist_enabled:
        whitelist = session.scalar(
            select(Whitelist).where(
                Whitelist.tenant_id == dataset.tenant_id,
                Whitelist.category == "vector_db",
            )
        )
        if whitelist is not None:
            vector_type = "tidb_on_qdrant"
    if not vector_type:
        raise ValueError("Vector store must be specified.")
    return vector_type


def resolve_vector_binding(
    dataset: Dataset | VectorTarget,
    *,
    session: Session,
    vector_store: str | None,
    whitelist_enabled: bool,
) -> tuple[str, str | None]:
    """Read the route and the current annotation collection, including uncommitted bindings."""
    route = resolve_dataset_vector_type(
        dataset,
        session=session,
        vector_store=vector_store,
        whitelist_enabled=whitelist_enabled,
    )
    if route == VectorType.QDRANT and dataset.collection_binding_id:
        return route, require_collection_name(session, dataset.collection_binding_id)
    return route, None


def lock_dataset_row_for_child_write(session: Session, *, tenant_id: str, dataset_id: str) -> Dataset | None:
    """Serialize child writes with deletion and recheck that the parent still exists.

    Dataset deletion takes the same row lock before it snapshots descendants. A
    child writer that wins the lock therefore commits before that snapshot; a
    writer that loses waits for deletion and observes that the dataset is gone.
    ``populate_existing`` makes the locking read refresh an identity already
    present in a MySQL repeatable-read session.
    """

    return session.scalar(
        select(Dataset)
        .where(
            Dataset.id == dataset_id,
            Dataset.tenant_id == tenant_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def lock_dataset_row_for_child_append(session: Session, *, tenant_id: str, dataset_id: str) -> Dataset | None:
    """Keep an append-only child write mutually exclusive with parent deletion.

    A shared current read lets independent query-history writers proceed together,
    while still conflicting with the exclusive lock used by dataset deletion.
    Writers that allocate document positions or mutate parent state must continue
    to use :func:`lock_dataset_row_for_child_write`.
    """

    return session.scalar(
        select(Dataset)
        .where(
            Dataset.id == dataset_id,
            Dataset.tenant_id == tenant_id,
        )
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )


def get_query_upload_files(query: DatasetQuery, file_ids: set[str], *, session: Session) -> dict[str, UploadFile]:
    """Resolve historical file references within the dataset's tenant.

    Accept raw historical IDs, ignoring invalid UUIDs before querying. Return
    found files keyed by the original IDs, including noncanonical UUID aliases.
    Use the caller's session without committing, rolling back, or closing it;
    database failures propagate rather than being treated as missing files.
    """
    normalized_ids: dict[str, str] = {}
    for file_id in file_ids:
        with suppress(ValueError):
            normalized_ids[file_id] = str(UUID(file_id))
    if not normalized_ids:
        return {}
    rows = session.scalars(
        select(UploadFile)
        .join(Dataset, Dataset.tenant_id == UploadFile.tenant_id)
        .where(Dataset.id == query.dataset_id, UploadFile.id.in_(set(normalized_ids.values())))
    ).all()
    files = {file.id: file for file in rows}
    return {original: files[normalized] for original, normalized in normalized_ids.items() if normalized in files}


def get_dataset_keyword_table(
    dataset: Dataset | VectorTarget,
    *,
    session: Session,
    current: bool = False,
    shared: bool = False,
) -> DatasetKeywordTable | None:
    """Return the dataset's keyword row from the caller's transaction.

    ``current=True`` performs a locking read so MySQL ``REPEATABLE READ`` sees
    commits made after the caller established its snapshot. ``shared=True`` is
    valid only for a current read and permits concurrent readers while still
    waiting for keyword writers. Current reads refresh an identity already
    present in the session.
    """

    statement = select(DatasetKeywordTable).where(DatasetKeywordTable.dataset_id == dataset.id)
    if current:
        statement = statement.with_for_update(read=shared).execution_options(populate_existing=True)
    return session.scalar(statement)


def get_dataset_creator(dataset: Dataset, *, session: Session) -> Account | None:
    return session.get(Account, dataset.created_by)


def _latest_process_rule(session: Session, *, tenant_id: str, dataset_id: str) -> DatasetProcessRule | None:
    return session.scalar(
        select(DatasetProcessRule)
        .join(Dataset, Dataset.id == DatasetProcessRule.dataset_id)
        .where(Dataset.tenant_id == tenant_id, Dataset.id == dataset_id)
        .order_by(DatasetProcessRule.created_at.desc())
        .limit(1)
    )


def get_latest_dataset_process_rule(dataset: Dataset, *, session: Session) -> DatasetProcessRule | None:
    return _latest_process_rule(session, tenant_id=dataset.tenant_id, dataset_id=dataset.id)


def get_dataset_doc_form(dataset: Dataset, *, session: Session) -> str | None:
    if dataset.chunk_structure:
        return dataset.chunk_structure
    return session.scalar(
        select(Document.doc_form)
        .where(Document.dataset_id == dataset.id, Document.tenant_id == dataset.tenant_id)
        .limit(1)
    )


@dataclass(frozen=True)
class DatasetDetailPrefetch:
    """Batch-loaded values backing the session-scoped fields of a page of datasets.

    Building a detail response for a single dataset issues about ten queries for
    that row alone, so a list endpoint costs one query per dataset per field.
    Loading the same values for every dataset on the page up front keeps the
    query count bounded regardless of the page size.
    """

    app_counts: dict[str, int] = field(default_factory=dict)
    document_counts: dict[str, int] = field(default_factory=dict)
    word_counts: dict[str, int] = field(default_factory=dict)
    available_document_counts: dict[str, int] = field(default_factory=dict)
    author_names: dict[str, str] = field(default_factory=dict)
    tags: dict[tuple[str, str], list[Tag]] = field(default_factory=dict)
    doc_forms: dict[tuple[str, str], str | None] = field(default_factory=dict)
    external_knowledge_infos: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    doc_metadata: dict[str, list[DatasetMetadata]] = field(default_factory=dict)
    pipeline_published: dict[str, bool] = field(default_factory=dict)


def build_dataset_detail_prefetch(datasets: Sequence[Dataset], *, session: Session) -> DatasetDetailPrefetch:
    """Load every session-scoped detail field for the given datasets in a fixed number of queries."""
    dataset_ids = [dataset.id for dataset in datasets]
    if not dataset_ids:
        return DatasetDetailPrefetch()

    dataset_owners = [(dataset.tenant_id, dataset.id) for dataset in datasets]

    app_counts = dict(
        session.execute(
            select(AppDatasetJoin.dataset_id, func.count(AppDatasetJoin.id))
            .where(
                AppDatasetJoin.dataset_id.in_(dataset_ids),
                App.id == AppDatasetJoin.app_id,
                tuple_(App.tenant_id, AppDatasetJoin.dataset_id).in_(dataset_owners),
            )
            .group_by(AppDatasetJoin.dataset_id)
        )
        .tuples()
        .all()
    )

    document_counts: dict[str, int] = {}
    word_counts: dict[str, int] = {}
    available_document_counts: dict[str, int] = {}
    available_document_case = sa.case(
        (
            sa.and_(
                Document.indexing_status == "completed",
                Document.enabled.is_(True),
                Document.archived.is_(False),
            ),
            1,
        ),
        else_=0,
    )
    document_rows = session.execute(
        select(
            Document.dataset_id,
            func.count(Document.id),
            func.coalesce(func.sum(Document.word_count), 0),
            func.coalesce(func.sum(available_document_case), 0),
        )
        .where(tuple_(Document.tenant_id, Document.dataset_id).in_(dataset_owners))
        .group_by(Document.dataset_id)
    ).all()
    for dataset_id, document_count, word_count, available_count in document_rows:
        document_counts[dataset_id] = document_count
        word_counts[dataset_id] = word_count
        available_document_counts[dataset_id] = available_count

    # doc_form only falls back to the documents table for datasets without a
    # chunk structure of their own.
    doc_forms: dict[tuple[str, str], str | None] = {}
    doc_form_dataset_ids = [dataset.id for dataset in datasets if not dataset.chunk_structure]
    if doc_form_dataset_ids:
        doc_forms = {
            (dataset_id, tenant_id): doc_form
            for dataset_id, tenant_id, doc_form in session.execute(
                select(Document.dataset_id, Document.tenant_id, func.min(Document.doc_form))
                .where(
                    Document.dataset_id.in_(doc_form_dataset_ids),
                    tuple_(Document.tenant_id, Document.dataset_id).in_(dataset_owners),
                )
                .group_by(Document.dataset_id, Document.tenant_id)
            ).all()
        }

    author_ids = {dataset.created_by for dataset in datasets if dataset.created_by}
    author_names = dict(
        session.execute(select(Account.id, Account.name).where(Account.id.in_(author_ids))).tuples().all()
    )

    tags: dict[tuple[str, str], list[Tag]] = {}
    tag_rows = session.execute(
        select(TagBinding.target_id, TagBinding.tenant_id, Tag)
        .join(TagBinding, Tag.id == TagBinding.tag_id)
        .where(
            tuple_(TagBinding.tenant_id, TagBinding.target_id).in_(dataset_owners),
            Tag.tenant_id == TagBinding.tenant_id,
            Tag.type == "knowledge",
        )
    ).all()
    for target_id, tenant_id, tag in tag_rows:
        tags.setdefault((target_id, tenant_id), []).append(tag)

    doc_metadata: dict[str, list[DatasetMetadata]] = {}
    for dataset_metadata in session.scalars(
        select(DatasetMetadata).where(tuple_(DatasetMetadata.tenant_id, DatasetMetadata.dataset_id).in_(dataset_owners))
    ).all():
        doc_metadata.setdefault(dataset_metadata.dataset_id, []).append(dataset_metadata)

    pipeline_ids = {dataset.pipeline_id for dataset in datasets if dataset.pipeline_id}
    pipeline_published: dict[str, bool] = {}
    if pipeline_ids:
        pipeline_owners = [(dataset.tenant_id, dataset.pipeline_id) for dataset in datasets if dataset.pipeline_id]
        pipeline_published = dict(
            session.execute(
                select(Pipeline.id, Pipeline.is_published).where(
                    tuple_(Pipeline.tenant_id, Pipeline.id).in_(pipeline_owners)
                )
            )
            .tuples()
            .all()
        )

    return DatasetDetailPrefetch(
        app_counts=app_counts,
        document_counts=document_counts,
        word_counts=word_counts,
        available_document_counts=available_document_counts,
        author_names=author_names,
        tags=tags,
        doc_forms=doc_forms,
        external_knowledge_infos=_load_external_knowledge_infos(datasets, session=session),
        doc_metadata=doc_metadata,
        pipeline_published=pipeline_published,
    )


def _load_external_knowledge_infos(
    datasets: Sequence[Dataset], *, session: Session
) -> dict[tuple[str, str], dict[str, Any]]:
    external_datasets = [dataset for dataset in datasets if dataset.provider == "external"]
    if not external_datasets:
        return {}

    external_owners = [(dataset.tenant_id, dataset.id) for dataset in external_datasets]
    external_tenant_ids = {dataset.tenant_id for dataset in external_datasets}
    bindings = session.scalars(
        select(ExternalKnowledgeBindings).where(
            tuple_(ExternalKnowledgeBindings.tenant_id, ExternalKnowledgeBindings.dataset_id).in_(external_owners),
        )
    ).all()
    if not bindings:
        return {}

    apis = {
        (api.id, api.tenant_id): api
        for api in session.scalars(
            select(ExternalKnowledgeApis).where(
                ExternalKnowledgeApis.id.in_({binding.external_knowledge_api_id for binding in bindings}),
                ExternalKnowledgeApis.tenant_id.in_(external_tenant_ids),
            )
        ).all()
    }

    infos: dict[tuple[str, str], dict[str, Any]] = {}
    for binding in bindings:
        info = Dataset.build_external_knowledge_info(
            binding, apis.get((binding.external_knowledge_api_id, binding.tenant_id))
        )
        if info is not None:
            infos[(binding.dataset_id, binding.tenant_id)] = info
    return infos


def stage_dataset_queries(
    session: Session,
    *,
    tenant_id: str,
    dataset_ids: Sequence[str],
    content: str,
    source: DatasetQuerySource,
    source_app_id: str | None,
    created_by_role: CreatorUserRole,
    created_by: str,
) -> int:
    """Stage append-only query history while holding parent liveness locks."""

    locked_dataset_ids: list[str] = []
    for dataset_id in sorted(set(dataset_ids)):
        if lock_dataset_row_for_child_append(session, tenant_id=tenant_id, dataset_id=dataset_id) is not None:
            locked_dataset_ids.append(dataset_id)
    session.add_all(
        [
            DatasetQuery(
                dataset_id=dataset_id,
                content=content,
                source=source,
                source_app_id=source_app_id,
                created_by_role=created_by_role,
                created_by=created_by,
            )
            for dataset_id in locked_dataset_ids
        ]
    )
    return len(locked_dataset_ids)


def list_upgrade_model_defaults(session: Session, *, tenant_id: str) -> Sequence[TenantDefaultModel]:
    return session.scalars(
        select(TenantDefaultModel).where(
            TenantDefaultModel.tenant_id == tenant_id,
            TenantDefaultModel.model_type.in_((ModelType.TEXT_EMBEDDING, ModelType.RERANK, ModelType.LLM)),
        )
    ).all()


def dataset_for_tenant_query(*, tenant_id: str, dataset_id: str) -> Select[tuple[Dataset]]:
    """Base ownership predicate. Writers choose the locking mode in their transaction."""
    return select(Dataset).where(Dataset.id == dataset_id, Dataset.tenant_id == tenant_id)


def get_dataset_for_tenant(session: Session, *, tenant_id: str, dataset_id: str) -> Dataset | None:
    return session.scalar(dataset_for_tenant_query(tenant_id=tenant_id, dataset_id=dataset_id).limit(1))


def list_datasets_by_ids(
    session: Session,
    *,
    tenant_id: str,
    dataset_ids: Sequence[str],
    actor_id: str | None = None,
    accessible_dataset_ids: Sequence[str] | None = None,
    include_own_datasets: bool = False,
) -> tuple[list[Dataset], int]:
    """List tenant-owned datasets for trusted internal ID validation.

    Account-facing callers must use :func:`list_visible_datasets_by_ids`, which
    also applies legacy dataset permissions.
    """

    unique_ids = tuple(dict.fromkeys(dataset_ids))
    if not unique_ids:
        return [], 0
    statement = select(Dataset).where(Dataset.id.in_(unique_ids), Dataset.tenant_id == tenant_id)
    if accessible_dataset_ids is not None:
        allowed_ids = set(unique_ids).intersection(accessible_dataset_ids)
        scope: sa.ColumnElement[bool] = Dataset.id.in_(allowed_ids)
        if include_own_datasets and actor_id is not None:
            scope = sa.or_(Dataset.maintainer == actor_id, scope)
        statement = statement.where(scope)
    page = paginate_query(statement, session=session, page=1, per_page=len(unique_ids), max_per_page=len(unique_ids))
    return page.items, page.total


def _apply_resolved_dataset_scope(
    statement: sa.Select[tuple[Dataset]],
    *,
    actor_id: str | None,
    accessible_dataset_ids: Sequence[str] | None,
    include_own_datasets: bool,
) -> sa.Select[tuple[Dataset]]:
    if accessible_dataset_ids is None:
        return statement
    scope: sa.ColumnElement[bool] = Dataset.id.in_(accessible_dataset_ids)
    if include_own_datasets and actor_id is not None:
        scope = sa.or_(Dataset.maintainer == actor_id, scope)
    return statement.where(scope)


def active_dataset_grant(tenant_id: str | InstrumentedAttribute[str]) -> sa.ColumnElement[bool]:
    """A retained permission row is not proof of a current grant."""
    return sa.and_(DatasetPermission.tenant_id == tenant_id, DatasetPermission.has_permission.is_(True))


def _apply_account_visibility(
    statement: sa.Select[tuple[Dataset]],
    *,
    tenant_id: str,
    actor_id: str | None,
    actor_role: TenantAccountRole | None,
    rbac_enabled: bool,
    include_all: bool,
) -> sa.Select[tuple[Dataset]]:
    """Apply the account visibility shared by paginated and explicit-ID lists."""

    if actor_id is None:
        return statement.where(sa.false() if rbac_enabled else Dataset.permission == PermissionEnum.ALL_TEAM)
    if rbac_enabled:
        return statement

    permitted_ids = select(DatasetPermission.dataset_id).where(
        active_dataset_grant(tenant_id), DatasetPermission.account_id == actor_id
    )
    if actor_role == TenantAccountRole.DATASET_OPERATOR:
        # Classic operator listings and token candidates require an explicit workspace grant.
        return statement.where(Dataset.id.in_(permitted_ids))
    if actor_role == TenantAccountRole.OWNER and include_all:
        return statement
    return statement.where(
        sa.or_(
            Dataset.permission == PermissionEnum.ALL_TEAM,
            sa.and_(Dataset.permission == PermissionEnum.ONLY_ME, Dataset.maintainer == actor_id),
            sa.and_(Dataset.permission == PermissionEnum.PARTIAL_TEAM, Dataset.id.in_(permitted_ids)),
        )
    )


def visible_upgrade_dataset_ids(
    session: Session,
    *,
    tenant_id: str,
    actor_id: str,
    actor_role: TenantAccountRole,
    dataset_ids: Sequence[str],
    accessible_dataset_ids: Sequence[str] | None,
    include_own_datasets: bool,
    rbac_enabled: bool,
) -> set[str]:
    """Return eligible recovery targets for a verified member, constrained by the caller's resolved scope.

    Maintainers can recover their jobs. Unlike listing an operator's explicit grants, recovery must
    also reject an old grant after a private visibility change. Never load unrelated job details.
    """
    statement = _apply_resolved_dataset_scope(
        select(Dataset).where(Dataset.tenant_id == tenant_id, Dataset.id.in_(dataset_ids)),
        actor_id=actor_id,
        accessible_dataset_ids=accessible_dataset_ids,
        include_own_datasets=include_own_datasets,
    )
    if not rbac_enabled:
        grants = select(DatasetPermission.dataset_id).where(
            active_dataset_grant(tenant_id), DatasetPermission.account_id == actor_id
        )
        shared = sa.and_(Dataset.permission == PermissionEnum.PARTIAL_TEAM, Dataset.id.in_(grants))
        team = Dataset.permission == PermissionEnum.ALL_TEAM
        if actor_role == TenantAccountRole.DATASET_OPERATOR:
            team = sa.and_(team, Dataset.id.in_(grants))
        statement = statement.where(sa.or_(Dataset.maintainer == actor_id, shared, team))
    return set(session.scalars(statement.with_only_columns(Dataset.id)))


def list_visible_datasets_by_ids(
    session: Session,
    *,
    tenant_id: str,
    dataset_ids: Sequence[str],
    actor_id: str | None,
    actor_role: TenantAccountRole | None,
    rbac_enabled: bool,
    include_all: bool,
    accessible_dataset_ids: Sequence[str] | None,
    include_own_datasets: bool,
    account_visibility: bool,
    creator_ids: Sequence[str] = (),
) -> tuple[list[Dataset], int]:
    """List requested datasets under the same policy as the ordinary list.

    ``account_visibility`` has the meaning documented on
    :func:`list_visible_datasets`: ``False`` bounds the result only by tenant
    and ``accessible_dataset_ids``.
    """

    unique_ids = tuple(dict.fromkeys(dataset_ids))
    if not unique_ids:
        return [], 0
    statement = select(Dataset).where(Dataset.id.in_(unique_ids), Dataset.tenant_id == tenant_id)
    statement = _apply_resolved_dataset_scope(
        statement,
        actor_id=actor_id,
        accessible_dataset_ids=accessible_dataset_ids,
        include_own_datasets=include_own_datasets,
    )
    if account_visibility:
        statement = _apply_account_visibility(
            statement,
            tenant_id=tenant_id,
            actor_id=actor_id,
            actor_role=actor_role,
            rbac_enabled=rbac_enabled,
            include_all=include_all,
        )
    if creator_ids:
        statement = statement.where(Dataset.created_by.in_(tuple(dict.fromkeys(creator_ids))))
    page = paginate_query(statement, session=session, page=1, per_page=len(unique_ids), max_per_page=len(unique_ids))
    return page.items, page.total


def get_dataset_list_actor_role(session: Session, *, tenant_id: str, actor_id: str) -> TenantAccountRole | None:
    """Return the actor's detached workspace role for dataset visibility rules."""

    return session.scalar(
        select(TenantAccountJoin.role)
        .join(Account, Account.id == TenantAccountJoin.account_id)
        .where(TenantAccountJoin.tenant_id == tenant_id, TenantAccountJoin.account_id == actor_id)
        .limit(1)
    )


def dataset_permission_members_query(dataset_ids: Sequence[str]) -> Select[tuple[str, str]]:
    """Match each grant to its dataset owner, including in multi-workspace migration batches."""
    return (
        select(DatasetPermission.dataset_id, DatasetPermission.account_id)
        .join(Dataset, Dataset.id == DatasetPermission.dataset_id)
        .where(DatasetPermission.dataset_id.in_(dataset_ids), active_dataset_grant(Dataset.tenant_id))
        .order_by(DatasetPermission.dataset_id, DatasetPermission.account_id, DatasetPermission.id)
    )


def list_dataset_permission_member_ids(
    session: Session, *, tenant_id: str, dataset_ids: Sequence[str]
) -> Mapping[str, tuple[str, ...]]:
    """Return permission members for tenant-owned datasets in stable order."""

    unique_ids = tuple(dict.fromkeys(dataset_ids))
    if not unique_ids:
        return {}
    members: dict[str, list[str]] = {}
    rows = session.execute(dataset_permission_members_query(unique_ids).where(Dataset.tenant_id == tenant_id))
    for dataset_id, account_id in rows:
        members.setdefault(dataset_id, []).append(account_id)
    return {dataset_id: tuple(account_ids) for dataset_id, account_ids in members.items()}


def list_visible_datasets(
    session: Session,
    *,
    tenant_id: str,
    actor_id: str | None,
    actor_role: TenantAccountRole | None,
    rbac_enabled: bool,
    include_all: bool,
    accessible_dataset_ids: Sequence[str] | None,
    include_own_datasets: bool,
    account_visibility: bool,
    keyword: str | None,
    tag_target_ids: Sequence[str] | None,
    page: int,
    per_page: int,
    creator_ids: Sequence[str] = (),
    for_selection: bool = False,
    dataset_ids: Sequence[str] | None = None,
) -> tuple[list[Dataset], int]:
    """List datasets using access decisions already resolved by the application adapter.

    ``account_visibility=True`` is the account-facing listing: the legacy
    per-account dataset ACL of ``actor_id``/``actor_role`` is applied on top of
    the resolved scope. ``account_visibility=False`` is the workspace-scope
    listing used by Dataset Service API callers, which are admitted to the
    whole workspace rather than acting as one member: the account ACL,
    ``actor_role``, ``rbac_enabled`` and ``include_all`` are ignored and the
    result is bounded only by ``tenant_id`` and, when not ``None``,
    ``accessible_dataset_ids`` (the resource grant).
    """

    statement = select(Dataset).where(Dataset.tenant_id == tenant_id).order_by(Dataset.created_at.desc(), Dataset.id)
    statement = _apply_resolved_dataset_scope(
        statement,
        actor_id=actor_id,
        accessible_dataset_ids=accessible_dataset_ids,
        include_own_datasets=include_own_datasets,
    )
    if account_visibility:
        statement = _apply_account_visibility(
            statement,
            tenant_id=tenant_id,
            actor_id=actor_id,
            actor_role=actor_role,
            rbac_enabled=rbac_enabled,
            include_all=include_all,
        )

    if dataset_ids is not None:
        statement = statement.where(Dataset.id.in_(dataset_ids))
    if for_selection:
        statement = statement.order_by(None).order_by(
            Dataset.name.collate(
                {"sqlite": "BINARY", "postgresql": "C", "mysql": "utf8mb4_bin"}[session.get_bind().dialect.name]
            ),
            Dataset.id,
        )
    if keyword:
        pattern = f"%{escape_like_pattern(keyword)}%"
        name_filter = Dataset.name.ilike(pattern, escape="\\")
        statement = statement.where(
            sa.or_(name_filter, sa.cast(Dataset.id, sa.String).ilike(pattern, escape="\\"))
            if for_selection
            else name_filter
        )
    if creator_ids:
        statement = statement.where(Dataset.created_by.in_(tuple(dict.fromkeys(creator_ids))))
    if tag_target_ids is not None:
        if not tag_target_ids:
            return [], 0
        statement = statement.where(Dataset.id.in_(tag_target_ids))

    result = paginate_query(statement, session=session, page=page, per_page=per_page, max_per_page=100)
    return result.items, result.total


def get_dataset_process_rules(
    session: Session, *, tenant_id: str, dataset_id: str
) -> tuple[ProcessRuleMode, dict[str, Any]]:
    rule = _latest_process_rule(session, tenant_id=tenant_id, dataset_id=dataset_id)
    if rule is None:
        return ProcessRuleMode.CUSTOM, {
            "pre_processing_rules": [dict(item) for item in _DEFAULT_PROCESS_RULES["pre_processing_rules"]],
            "segmentation": dict(_DEFAULT_PROCESS_RULES["segmentation"]),
        }
    return rule.mode, dict(rule.rules_dict or {})


def dataset_process_rule_query(*, dataset_id: str, process_rule_id: str) -> Select[tuple[DatasetProcessRule]]:
    """Match a process rule within its parent. Direct lookups also require a tenant predicate."""
    return select(DatasetProcessRule).where(
        DatasetProcessRule.id == process_rule_id, DatasetProcessRule.dataset_id == dataset_id
    )


def list_dataset_queries(
    session: Session,
    *,
    tenant_id: str,
    dataset_id: str,
    page: int,
    per_page: int,
) -> tuple[list[DatasetQuery], int]:
    statement = (
        select(DatasetQuery)
        .join(Dataset, Dataset.id == DatasetQuery.dataset_id)
        .where(Dataset.tenant_id == tenant_id, Dataset.id == dataset_id)
        .order_by(DatasetQuery.created_at.desc(), DatasetQuery.id)
    )
    result = paginate_query(statement, page=page, per_page=per_page, max_per_page=100, session=session)
    return result.items, result.total


def list_related_apps(session: Session, *, tenant_id: str, dataset_id: str) -> Sequence[AppDatasetJoin]:
    return session.scalars(
        select(AppDatasetJoin)
        .join(Dataset, Dataset.id == AppDatasetJoin.dataset_id)
        .join(App, App.id == AppDatasetJoin.app_id)
        .where(
            Dataset.tenant_id == tenant_id,
            Dataset.id == dataset_id,
            App.tenant_id == tenant_id,
        )
        .order_by(AppDatasetJoin.created_at.desc(), AppDatasetJoin.id)
    ).all()


def list_auto_disabled_document_ids(
    session: Session,
    *,
    tenant_id: str,
    dataset_id: str,
    created_after: datetime,
) -> list[str]:
    return list(
        session.scalars(
            select(DatasetAutoDisableLog.document_id)
            .join(Dataset, Dataset.id == DatasetAutoDisableLog.dataset_id)
            .where(
                Dataset.tenant_id == tenant_id,
                Dataset.id == dataset_id,
                DatasetAutoDisableLog.tenant_id == tenant_id,
                DatasetAutoDisableLog.created_at >= created_after,
            )
            .order_by(DatasetAutoDisableLog.created_at.desc(), DatasetAutoDisableLog.id)
        ).all()
    )


def get_or_create_dataset_collection_binding(
    session: Session,
    *,
    provider_name: str,
    model_name: str,
    collection_type: str = "dataset",
) -> DatasetCollectionBinding:
    binding = session.scalar(
        select(DatasetCollectionBinding)
        .where(
            DatasetCollectionBinding.provider_name == provider_name,
            DatasetCollectionBinding.model_name == model_name,
            DatasetCollectionBinding.type == collection_type,
        )
        .order_by(DatasetCollectionBinding.created_at)
        .limit(1)
    )
    if binding is None:
        binding = DatasetCollectionBinding(
            provider_name=provider_name,
            model_name=model_name,
            collection_name=Dataset.gen_collection_name_by_id(str(uuid.uuid4())),
            type=collection_type,
        )
        session.add(binding)
        session.flush()
    return binding


def get_dataset_collection_binding(
    session: Session,
    *,
    binding_id: str,
    collection_type: str = "dataset",
) -> DatasetCollectionBinding | None:
    return session.scalar(
        select(DatasetCollectionBinding)
        .where(
            DatasetCollectionBinding.id == binding_id,
            DatasetCollectionBinding.type == collection_type,
        )
        .order_by(DatasetCollectionBinding.created_at)
        .limit(1)
    )


def load_dataset_detail(
    dataset: Dataset, *, session: Session, prefetch: DatasetDetailPrefetch | None = None
) -> DatasetDetailRecord:
    values = prefetch if prefetch is not None else build_dataset_detail_prefetch([dataset], session=session)
    return _dataset_detail_values(dataset, values)


def load_dataset_details(datasets: Sequence[Dataset], *, session: Session) -> list[DatasetDetailRecord]:
    """Read a page in one batch and return values with no ORM or session references."""
    prefetch = build_dataset_detail_prefetch(datasets, session=session)
    return [_dataset_detail_values(dataset, prefetch) for dataset in datasets]


def _dataset_detail_values(dataset: Dataset, prefetch: DatasetDetailPrefetch) -> DatasetDetailRecord:
    owner = (dataset.id, dataset.tenant_id)
    retrieval_model = dataset.retrieval_model_dict
    return {
        "id": dataset.id,
        "name": dataset.name,
        "description": dataset.description,
        "provider": dataset.provider,
        "permission": dataset.permission,
        "data_source_type": dataset.data_source_type,
        "indexing_technique": dataset.indexing_technique,
        "keyword_number": dataset.keyword_number,
        "app_count": prefetch.app_counts.get(dataset.id, 0),
        "document_count": prefetch.document_counts.get(dataset.id, 0),
        "word_count": prefetch.word_counts.get(dataset.id, 0),
        "created_by": dataset.created_by,
        "author_name": prefetch.author_names.get(dataset.created_by),
        "created_at": dataset.created_at,
        "updated_by": dataset.updated_by,
        "updated_at": dataset.updated_at,
        "embedding_model": dataset.embedding_model,
        "embedding_model_provider": dataset.embedding_model_provider,
        "embedding_available": vars(dataset).get("embedding_available"),
        "retrieval_model_dict": retrieval_model,
        "summary_index_setting": dataset.summary_index_setting,
        "tags": [{"id": tag.id, "name": tag.name, "type": tag.type} for tag in prefetch.tags.get(owner, [])],
        "doc_form": dataset.chunk_structure or prefetch.doc_forms.get(owner),
        "external_knowledge_info": prefetch.external_knowledge_infos.get(owner)
        if dataset.provider == "external"
        else None,
        "external_retrieval_model": {"top_k": retrieval_model["top_k"], **dataset.external_retrieval_model},
        "doc_metadata": dataset.build_doc_metadata(prefetch.doc_metadata.get(dataset.id, [])),
        "built_in_field_enabled": dataset.built_in_field_enabled,
        "pipeline_id": dataset.pipeline_id,
        "runtime_mode": dataset.runtime_mode,
        "chunk_structure": dataset.chunk_structure,
        "icon_info": dataset.icon_info,
        "is_published": prefetch.pipeline_published.get(dataset.pipeline_id, False) if dataset.pipeline_id else False,
        "total_documents": prefetch.document_counts.get(dataset.id, 0),
        "total_available_documents": prefetch.available_document_counts.get(dataset.id, 0),
        "enable_api": dataset.enable_api,
        "is_multimodal": dataset.is_multimodal,
        "permission_keys": vars(dataset).get("permission_keys", []),
        "maintainer": dataset.maintainer,
    }


def _status(document: Document, counts: tuple[int, int] | None = None) -> IndexingStatusRecord:
    result: IndexingStatusRecord = {
        "id": document.id,
        "indexing_status": document.indexing_status,
        "processing_started_at": document.processing_started_at,
        "parsing_completed_at": document.parsing_completed_at,
        "cleaning_completed_at": document.cleaning_completed_at,
        "splitting_completed_at": document.splitting_completed_at,
        "completed_at": document.completed_at,
        "paused_at": document.paused_at,
        "error": document.error,
        "stopped_at": document.stopped_at,
    }
    if counts is not None:
        result.update(completed_segments=counts[0], total_segments=counts[1])
    return result


class _StoredQueryContent(TypedDict):
    content_type: QueryType
    content: str


_query_adapter = TypeAdapter(_StoredQueryContent | list[_StoredQueryContent])


def _query_content(query: DatasetQuery) -> list[QueryContent]:
    """Read structured audit content, preserving legacy plain-text queries."""
    try:
        decoded = _query_adapter.validate_json(query.content)
        raw_records = decoded if isinstance(decoded, list) else [decoded]
    except ValidationError:
        raw_records = []
    if not raw_records:
        return [{"content_type": QueryType.TEXT_QUERY, "content": query.content, "file_info": None}]
    return [
        {"content_type": item["content_type"], "content": item["content"], "file_info": None} for item in raw_records
    ]


def get_dataset_queries(queries: Sequence[DatasetQuery], *, session: Session) -> list[list[QueryContent]]:
    """Materialize a single dataset page with at most one attachment lookup, preserving aliases and order."""
    if not queries:
        return []
    first = queries[0]
    if any(query.dataset_id != first.dataset_id for query in queries):
        raise ValueError("Query page spans multiple datasets")
    page = [_query_content(query) for query in queries]
    files = get_query_upload_files(
        first,
        {item["content"] for records in page for item in records if item["content_type"] == QueryType.IMAGE_QUERY},
        session=session,
    )
    return [_render_query(records, files) for records in page]


def _render_query(records: list[QueryContent], files: dict[str, UploadFile]) -> list[QueryContent]:
    """Render prefetched items, leaving invalid and missing historical attachments empty."""
    result: list[QueryContent] = []
    for item in records:
        record: QueryContent = {"content_type": item["content_type"], "content": item["content"], "file_info": None}
        file = files.get(item["content"]) if item["content_type"] == QueryType.IMAGE_QUERY else None
        if file is not None:
            record["file_info"] = {
                "id": file.id,
                "name": file.name,
                "size": file.size,
                "extension": file.extension,
                "mime_type": file.mime_type,
            }
        result.append(record)
    return result


def require_collection_name(session: Session, binding_id: str) -> str:
    """Read a binding already selected by its owning dataset or annotation setting."""
    name = session.scalar(
        select(DatasetCollectionBinding.collection_name).where(DatasetCollectionBinding.id == binding_id)
    )
    if name is None:
        raise ValueError("Dataset Collection Bindings does not exist!")
    return name
