"""Resource access token persistence with repository-owned transactions and value results."""

from collections.abc import Set
from dataclasses import dataclass
from typing import override
from uuid import uuid4

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.sql.elements import ColumnElement

from constants.resource_access_token import TOKEN_PREFIX, ResourceAccessTokenResourceType
from libs.datetime_utils import naive_utc_now
from models.account import Tenant, TenantStatus
from models.dataset import Dataset
from models.model import App
from models.resource_access_token import ResourceAccessToken, ResourceAccessTokenRelation
from repositories.app.availability import (
    AppAvailabilityStatus,
    available_app,
    classify_app_row_availability_in_session,
)
from repositories.knowledge.dataset_read_repository import lock_dataset_row_for_child_write
from services.auth.resource_access_token_contracts import (
    BoundResource,
    ResourceAccessTokenAccess,
    ResourceAccessTokenCreateResult,
    ResourceAccessTokenForbiddenError,
    ResourceAccessTokenInvalidError,
    ResourceAccessTokenNotFoundError,
    ResourceAccessTokenResource,
    ResourceAccessTokenRow,
    mask_token,
)
from services.resource_access_token_service import ResourceAccessTokenCleanupStore, ResourceAccessTokenStore


@dataclass(frozen=True, slots=True)
class _LockedResourceState:
    resource: ResourceAccessTokenResource
    exists: bool
    enable_api: bool
    availability: AppAvailabilityStatus


class ResourceAccessTokenRepository(ResourceAccessTokenStore):
    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @override
    def create(
        self, tenant_id: str, created_by: str, name: str, resources: tuple[ResourceAccessTokenResource, ...]
    ) -> ResourceAccessTokenCreateResult:
        with self._session_factory.begin() as session:
            locked_resources = self._lock_resources(session, tenant_id, resources)
            self._validate_locked_resources(locked_resources)
            token = ResourceAccessToken(
                tenant_id=tenant_id,
                name=name,
                created_by=created_by,
                token=self._generate_token(session),
                track_id=self._generate_track_id(session),
            )
            session.add(token)
            session.flush()
            for resource in resources:
                session.add(self._relation(token.id, resource))
            session.flush()
            return ResourceAccessTokenCreateResult(
                token_id=token.id,
                token=token.token,
                rows=self._rows(session, tenant_id, (token.id,), include_token=True),
            )

    @override
    def list_rows(
        self, tenant_id: str, page: int, limit: int, keyword: str | None = None
    ) -> tuple[ResourceAccessTokenRow, ...]:
        with self._session_factory() as session:
            token_query = (
                select(ResourceAccessToken.id, ResourceAccessToken.created_at)
                .outerjoin(
                    ResourceAccessTokenRelation,
                    ResourceAccessTokenRelation.token_id == ResourceAccessToken.id,
                )
                .outerjoin(
                    App,
                    (App.id == ResourceAccessTokenRelation.app_id) & (App.tenant_id == tenant_id),
                )
                .outerjoin(
                    Dataset,
                    (Dataset.id == ResourceAccessTokenRelation.dataset_id) & (Dataset.tenant_id == tenant_id),
                )
                .where(ResourceAccessToken.tenant_id == tenant_id)
            )
            if keyword:
                token_query = token_query.where(self._keyword_filter(keyword))
            token_ids = tuple(
                row.id
                for row in session.execute(
                    token_query.distinct()
                    .order_by(ResourceAccessToken.created_at.desc())
                    .offset(max(page - 1, 0) * limit)
                    .limit(limit)
                )
            )
            return self._rows(session, tenant_id, token_ids, include_token=False)

    @override
    def count_tokens(self, tenant_id: str, keyword: str | None = None) -> int:
        with self._session_factory() as session:
            count_query = (
                select(func.count(func.distinct(ResourceAccessToken.id)))
                .outerjoin(
                    ResourceAccessTokenRelation,
                    ResourceAccessTokenRelation.token_id == ResourceAccessToken.id,
                )
                .outerjoin(
                    App,
                    (App.id == ResourceAccessTokenRelation.app_id) & (App.tenant_id == tenant_id),
                )
                .outerjoin(
                    Dataset,
                    (Dataset.id == ResourceAccessTokenRelation.dataset_id) & (Dataset.tenant_id == tenant_id),
                )
                .where(ResourceAccessToken.tenant_id == tenant_id)
            )
            if keyword:
                count_query = count_query.where(self._keyword_filter(keyword))
            return session.scalar(count_query) or 0

    @staticmethod
    def _keyword_filter(keyword: str) -> ColumnElement[bool]:
        from libs.helper import escape_like_pattern

        pattern = f"%{escape_like_pattern(keyword[:100])}%"
        return or_(
            ResourceAccessToken.name.ilike(pattern, escape="\\"),
            ResourceAccessToken.track_id.ilike(pattern, escape="\\"),
            ResourceAccessToken.token.ilike(pattern, escape="\\"),
            App.name.ilike(pattern, escape="\\"),
            Dataset.name.ilike(pattern, escape="\\"),
        )

    @override
    def update(
        self, tenant_id: str, token_id: str, name: str, resources: tuple[ResourceAccessTokenResource, ...] | None
    ) -> tuple[ResourceAccessTokenRow, ...]:
        with self._session_factory.begin() as session:
            # Resource deletion takes the parent row before any token row.
            # Keep the same lock order here so validation and relation writes are
            # protected by the parent lifecycle lock without deadlocking.
            locked_resources = self._lock_resources(session, tenant_id, resources) if resources is not None else ()
            token = self._get_token(session, tenant_id, token_id)
            if resources is not None:
                existing = session.scalars(
                    select(ResourceAccessTokenRelation).where(ResourceAccessTokenRelation.token_id == token.id)
                ).all()
                by_key = {self._relation_key(relation): relation for relation in existing}
                self._validate_locked_resources(locked_resources, existing_keys=frozenset(by_key))
                token.name = name
                desired_keys = {(resource.type, resource.id) for resource in resources}
                for key, relation in by_key.items():
                    if key not in desired_keys:
                        session.delete(relation)
                for resource in resources:
                    if (resource.type, resource.id) not in by_key:
                        session.add(self._relation(token.id, resource))
            else:
                token.name = name
            session.flush()
            return self._rows(session, tenant_id, (token.id,), include_token=False)

    @override
    def delete(self, tenant_id: str, token_id: str, relation_id: str) -> None:
        with self._session_factory.begin() as session:
            token = self._get_token(session, tenant_id, token_id)
            relation = session.scalar(
                select(ResourceAccessTokenRelation.id).where(
                    ResourceAccessTokenRelation.id == relation_id,
                    ResourceAccessTokenRelation.token_id == token.id,
                )
            )
            if relation is None:
                raise ResourceAccessTokenNotFoundError("Resource access token relation not found.")
            session.execute(delete(ResourceAccessTokenRelation).where(ResourceAccessTokenRelation.token_id == token.id))
            session.delete(token)

    @override
    def access_by_secret(self, token: str) -> ResourceAccessTokenAccess:
        with self._session_factory() as session:
            return self._access(session, ResourceAccessToken.token == token)

    @override
    def access_by_id(self, token_id: str) -> ResourceAccessTokenAccess:
        with self._session_factory() as session:
            return self._access(session, ResourceAccessToken.id == token_id)

    @override
    def record_usage(self, tenant_id: str, token_id: str) -> None:
        with self._session_factory.begin() as session:
            token = session.scalar(
                select(ResourceAccessToken)
                .where(ResourceAccessToken.id == token_id, ResourceAccessToken.tenant_id == tenant_id)
                .with_for_update()
            )
            if token is None:
                raise ResourceAccessTokenInvalidError("Resource access token is invalid.")
            token.last_used_at = naive_utc_now()

    @staticmethod
    def _get_token(session: Session, tenant_id: str, token_id: str) -> ResourceAccessToken:
        token = session.scalar(
            select(ResourceAccessToken)
            .where(ResourceAccessToken.id == token_id, ResourceAccessToken.tenant_id == tenant_id)
            .with_for_update()
        )
        if token is None:
            raise ResourceAccessTokenNotFoundError("Resource access token not found.")
        return token

    @staticmethod
    def _relation(token_id: str, resource: ResourceAccessTokenResource) -> ResourceAccessTokenRelation:
        return ResourceAccessTokenRelation(
            token_id=token_id,
            resource_type=resource.type,
            app_id=resource.id if resource.type == ResourceAccessTokenResourceType.APP else None,
            dataset_id=resource.id if resource.type == ResourceAccessTokenResourceType.KNOWLEDGE else None,
        )

    @staticmethod
    def _relation_key(relation: ResourceAccessTokenRelation) -> tuple[ResourceAccessTokenResourceType, str]:
        resource_id = (
            relation.app_id if relation.resource_type == ResourceAccessTokenResourceType.APP else relation.dataset_id
        )
        assert resource_id is not None
        return relation.resource_type, resource_id

    @classmethod
    def _lock_resources(
        cls, session: Session, tenant_id: str, resources: tuple[ResourceAccessTokenResource, ...]
    ) -> tuple[_LockedResourceState, ...]:
        """Lock resource parents in one stable order before locking a token."""

        return tuple(
            cls._lock_resource_parent(session, tenant_id, resource)
            for resource in sorted(resources, key=lambda item: (item.type.value, item.id))
        )

    @staticmethod
    def _validate_locked_resources(
        locked_resources: tuple[_LockedResourceState, ...],
        *,
        existing_keys: Set[tuple[ResourceAccessTokenResourceType, str]] = frozenset(),
    ) -> None:
        """Reject missing, API-disabled, or newly added quota-disabled bindings while preserving existing ones.

        Preconditions: ``locked_resources`` were locked in the caller's active transaction and
        ``existing_keys`` reflects the token's already-persisted bindings (empty on creation).
        Postconditions: returns ``None`` when every binding is permitted; raises
        ``ResourceAccessTokenNotFoundError`` or ``ResourceAccessTokenForbiddenError`` otherwise.
        """
        for state in locked_resources:
            if state.resource.type == ResourceAccessTokenResourceType.APP:
                if not state.exists:
                    raise ResourceAccessTokenNotFoundError("App not found.")
                if not state.enable_api:
                    raise ResourceAccessTokenForbiddenError("App API access is not enabled.")
                is_retained_quota_disabled = (
                    state.availability == AppAvailabilityStatus.DISABLED
                    and (state.resource.type, state.resource.id) in existing_keys
                )
                if state.availability != AppAvailabilityStatus.AVAILABLE and not is_retained_quota_disabled:
                    raise ResourceAccessTokenForbiddenError("App API access is not enabled.")
            else:
                if not state.exists:
                    raise ResourceAccessTokenNotFoundError("Knowledge base not found.")
                if not state.enable_api:
                    raise ResourceAccessTokenForbiddenError("Knowledge base API access is not enabled.")

    @staticmethod
    def _lock_app_row(session: Session, tenant_id: str, app_id: str) -> tuple[str, str, bool] | None:
        """Acquire a ``FOR UPDATE`` row lock on an App without running subqueries under the lock.

        Preconditions: ``session`` has an active transaction.
        Postconditions: returns ``(status, mode, enable_api)`` for the locked App row, or
        ``None`` when absent, without mutating state.
        """
        query = select(App.status, App.mode, App.enable_api).where(App.id == app_id, App.tenant_id == tenant_id)
        row = session.execute(query.with_for_update().execution_options(populate_existing=True)).one_or_none()
        if row is None:
            return None
        app_status, app_mode, enable_api = row
        return app_status, app_mode, bool(enable_api)

    @classmethod
    def _lock_resource_parent(
        cls, session: Session, tenant_id: str, resource: ResourceAccessTokenResource
    ) -> _LockedResourceState:
        if resource.type == ResourceAccessTokenResourceType.APP:
            locked = cls._lock_app_row(session, tenant_id, resource.id)
            if locked is None:
                return _LockedResourceState(
                    resource=resource,
                    exists=False,
                    enable_api=False,
                    availability=AppAvailabilityStatus.MISSING,
                )
            app_status, app_mode, enable_api = locked
            availability = (
                classify_app_row_availability_in_session(
                    session,
                    tenant_id=tenant_id,
                    app_id=resource.id,
                    status=app_status,
                    mode=app_mode,
                )
                if enable_api
                else AppAvailabilityStatus.MISSING
            )
            return _LockedResourceState(
                resource=resource,
                exists=True,
                enable_api=enable_api,
                availability=availability,
            )
        dataset = lock_dataset_row_for_child_write(session, tenant_id=tenant_id, dataset_id=resource.id)
        if dataset is None:
            return _LockedResourceState(
                resource=resource,
                exists=False,
                enable_api=False,
                availability=AppAvailabilityStatus.MISSING,
            )
        return _LockedResourceState(
            resource=resource,
            exists=True,
            enable_api=bool(dataset.enable_api),
            availability=AppAvailabilityStatus.AVAILABLE,
        )

    @staticmethod
    def _generate_token(session: Session) -> str:
        while True:
            value = f"{TOKEN_PREFIX}{uuid4()}"
            if not session.scalar(select(ResourceAccessToken.id).where(ResourceAccessToken.token == value)):
                return value

    @staticmethod
    def _generate_track_id(session: Session) -> str:
        while True:
            value = uuid4().hex
            if not session.scalar(select(ResourceAccessToken.id).where(ResourceAccessToken.track_id == value)):
                return value

    @classmethod
    def _rows(
        cls, session: Session, tenant_id: str, token_ids: tuple[str, ...], *, include_token: bool
    ) -> tuple[ResourceAccessTokenRow, ...]:
        rows = session.execute(
            select(ResourceAccessToken, ResourceAccessTokenRelation, App.name, Dataset.name)
            .join(ResourceAccessTokenRelation, ResourceAccessTokenRelation.token_id == ResourceAccessToken.id)
            .outerjoin(App, (App.id == ResourceAccessTokenRelation.app_id) & (App.tenant_id == tenant_id))
            .outerjoin(
                Dataset, (Dataset.id == ResourceAccessTokenRelation.dataset_id) & (Dataset.tenant_id == tenant_id)
            )
            .where(ResourceAccessToken.tenant_id == tenant_id, ResourceAccessToken.id.in_(token_ids))
            .order_by(ResourceAccessToken.created_at.desc(), ResourceAccessTokenRelation.created_at.desc())
        )
        return tuple(
            ResourceAccessTokenRow(
                token_id=token.id,
                relation_id=relation.id,
                name=token.name,
                track_id=token.track_id,
                token=token.token if include_token else None,
                masked_token=mask_token(token.token),
                resource_type=relation.resource_type,
                resource_id=cls._relation_key(relation)[1],
                resource_name=app_name or dataset_name or "",
                created_at=token.created_at,
                last_used_at=token.last_used_at,
            )
            for token, relation, app_name, dataset_name in rows
        )

    @classmethod
    def _access(cls, session: Session, token_filter: ColumnElement[bool]) -> ResourceAccessTokenAccess:
        """Read the token, bindings, and parent state from one database snapshot."""

        rows = session.execute(
            select(
                ResourceAccessToken,
                Tenant.status,
                ResourceAccessTokenRelation,
                App.id,
                available_app(),
                App.enable_api,
                Dataset.id,
                Dataset.enable_api,
            )
            .outerjoin(Tenant, Tenant.id == ResourceAccessToken.tenant_id)
            .outerjoin(
                ResourceAccessTokenRelation,
                ResourceAccessTokenRelation.token_id == ResourceAccessToken.id,
            )
            .outerjoin(
                App,
                (App.id == ResourceAccessTokenRelation.app_id) & (App.tenant_id == ResourceAccessToken.tenant_id),
            )
            .outerjoin(
                Dataset,
                (Dataset.id == ResourceAccessTokenRelation.dataset_id)
                & (Dataset.tenant_id == ResourceAccessToken.tenant_id),
            )
            .where(token_filter)
            .order_by(ResourceAccessTokenRelation.id)
        ).all()
        if not rows:
            raise ResourceAccessTokenInvalidError("Resource access token is invalid.")
        token = rows[0][0]
        tenant_status = rows[0][1]
        resources = tuple(
            BoundResource(
                type=relation.resource_type,
                id=cls._relation_key(relation)[1],
                exists=app_id is not None
                if relation.resource_type == ResourceAccessTokenResourceType.APP
                else dataset_id is not None,
                enabled=bool(app_enabled and app_available)
                if relation.resource_type == ResourceAccessTokenResourceType.APP
                else bool(dataset_enabled),
            )
            for _, _, relation, app_id, app_available, app_enabled, dataset_id, dataset_enabled in rows
            if relation is not None
        )
        return ResourceAccessTokenAccess(token.id, token.tenant_id, tenant_status == TenantStatus.NORMAL, resources)


class ResourceAccessTokenCleanupRepository(ResourceAccessTokenCleanupStore):
    def __init__(self, *, session: Session) -> None:
        self._session = session

    @override
    def delete_resource_relations(
        self, *, tenant_id: str, resource_type: ResourceAccessTokenResourceType, resource_id: str
    ) -> None:
        """Join a deletion transaction using parent -> token -> relation lock order."""
        session = self._session
        # If the parent still exists, serialize its deletion with new bindings.
        # Cleanup tasks may replay after the parent is gone, so absence is valid.
        if resource_type == ResourceAccessTokenResourceType.APP:
            ResourceAccessTokenRepository._lock_app_row(session, tenant_id, resource_id)
        else:
            lock_dataset_row_for_child_write(session, tenant_id=tenant_id, dataset_id=resource_id)
        field = (
            ResourceAccessTokenRelation.app_id
            if resource_type == ResourceAccessTokenResourceType.APP
            else ResourceAccessTokenRelation.dataset_id
        )
        token_ids = tuple(
            session.scalars(
                select(ResourceAccessToken.id)
                .where(
                    ResourceAccessToken.tenant_id == tenant_id,
                    ResourceAccessToken.id.in_(
                        select(ResourceAccessTokenRelation.token_id).where(
                            ResourceAccessTokenRelation.resource_type == resource_type,
                            field == resource_id,
                        )
                    ),
                )
                .order_by(ResourceAccessToken.id)
                .with_for_update()
            )
        )
        if not token_ids:
            return
        session.execute(
            delete(ResourceAccessTokenRelation).where(
                ResourceAccessTokenRelation.token_id.in_(token_ids),
                ResourceAccessTokenRelation.resource_type == resource_type,
                field == resource_id,
            )
        )
        session.execute(
            delete(ResourceAccessToken).where(
                ResourceAccessToken.tenant_id == tenant_id,
                ResourceAccessToken.id.in_(token_ids),
                ~select(ResourceAccessTokenRelation.id)
                .where(ResourceAccessTokenRelation.token_id == ResourceAccessToken.id)
                .exists(),
            )
        )
