"""
Integration tests for tenant-scoped dataset read repository functions.

This test suite covers:
- get_datasets - pagination, search, filtering, permissions
- get_dataset - single dataset retrieval
- get_datasets_by_ids - bulk retrieval
- get_process_rules - dataset processing rules
- get_dataset_queries - dataset query history
- get_related_apps - apps using the dataset
"""

import json
from uuid import uuid4

from sqlalchemy.orm import Session, sessionmaker

from core.rag.index_processor.constant.index_type import IndexTechniqueType
from enums import IconType
from enums.creator import CreatorUserRole
from models import AccountStatus, TenantStatus
from models.account import Account, Tenant, TenantAccountJoin, TenantAccountRole
from models.dataset import (
    AppDatasetJoin,
    Dataset,
    DatasetPermission,
    DatasetPermissionEnum,
    DatasetProcessRule,
    DatasetQuery,
)
from models.enums import DatasetQuerySource, DataSourceType, ProcessRuleMode, TagType
from models.model import App, AppMode, Tag, TagBinding
from repositories.knowledge.dataset_read_repository import (
    get_dataset_for_tenant,
    get_dataset_process_rules,
    list_dataset_queries,
    list_datasets_by_ids,
    list_related_apps,
    list_visible_datasets,
)
from repositories.tag_repository import TagRepository
from services.knowledge.documents.creation_adapters import default_document_process_rules


def _query_visible_datasets(
    session: Session,
    *,
    tenant_id: str,
    actor: Account | None = None,
    keyword: str | None = None,
    target_ids: list[str] | None = None,
    creator_ids: list[str] | None = None,
    include_all: bool = False,
    page: int = 1,
    per_page: int = 20,
) -> tuple[list[Dataset], int]:
    """Query a tenant's visible datasets, applying all provided filters in the caller's session."""
    return list_visible_datasets(
        session,
        tenant_id=tenant_id,
        actor_id=actor.id if actor else None,
        actor_role=actor.current_role if actor else None,
        rbac_enabled=False,
        include_all=include_all,
        accessible_dataset_ids=None,
        include_own_datasets=False,
        account_visibility=True,
        keyword=keyword,
        tag_target_ids=target_ids,
        creator_ids=creator_ids or (),
        page=page,
        per_page=per_page,
    )


class DatasetRetrievalTestDataFactory:
    """Factory class for creating database-backed test data for dataset retrieval integration tests."""

    @staticmethod
    def create_account_with_tenant(
        db_session_with_containers: Session, role: TenantAccountRole = TenantAccountRole.NORMAL
    ) -> tuple[Account, Tenant]:
        """Create an account and tenant with the specified role."""
        account = Account(
            email=f"{uuid4()}@example.com",
            name=f"user-{uuid4()}",
            interface_language="en-US",
            status=AccountStatus.ACTIVE,
        )
        tenant = Tenant(
            name=f"tenant-{uuid4()}",
            status=TenantStatus.NORMAL,
        )
        db_session_with_containers.add_all([account, tenant])
        db_session_with_containers.flush()

        join = TenantAccountJoin(
            tenant_id=tenant.id,
            account_id=account.id,
            role=role,
            current=True,
        )
        db_session_with_containers.add(join)
        db_session_with_containers.commit()

        account.set_current_tenant_with_session(tenant, session=db_session_with_containers)
        return account, tenant

    @staticmethod
    def create_account_in_tenant(
        db_session_with_containers: Session, tenant: Tenant, role: TenantAccountRole = TenantAccountRole.OWNER
    ) -> Account:
        """Create an account and add it to an existing tenant."""
        account = Account(
            email=f"{uuid4()}@example.com",
            name=f"user-{uuid4()}",
            interface_language="en-US",
            status=AccountStatus.ACTIVE,
        )
        db_session_with_containers.add(account)
        db_session_with_containers.flush()

        join = TenantAccountJoin(
            tenant_id=tenant.id,
            account_id=account.id,
            role=role,
            current=True,
        )
        db_session_with_containers.add(join)
        db_session_with_containers.commit()

        account.set_current_tenant_with_session(tenant, session=db_session_with_containers)
        return account

    @staticmethod
    def create_dataset(
        db_session_with_containers: Session,
        tenant_id: str,
        created_by: str,
        name: str = "Test Dataset",
        permission: DatasetPermissionEnum = DatasetPermissionEnum.ONLY_ME,
    ) -> Dataset:
        """Create a dataset."""
        dataset = Dataset(
            tenant_id=tenant_id,
            name=name,
            description="desc",
            data_source_type=DataSourceType.UPLOAD_FILE,
            indexing_technique=IndexTechniqueType.HIGH_QUALITY,
            created_by=created_by,
            maintainer=created_by,
            permission=permission,
            provider="vendor",
            retrieval_model={"top_k": 2},
        )
        db_session_with_containers.add(dataset)
        db_session_with_containers.commit()
        return dataset

    @staticmethod
    def create_dataset_permission(
        db_session_with_containers: Session, dataset_id: str, tenant_id: str, account_id: str
    ) -> DatasetPermission:
        """Create a dataset permission."""
        permission = DatasetPermission(
            dataset_id=dataset_id,
            tenant_id=tenant_id,
            account_id=account_id,
            has_permission=True,
        )
        db_session_with_containers.add(permission)
        db_session_with_containers.commit()
        return permission

    @staticmethod
    def create_dataset_query(
        db_session_with_containers: Session, dataset_id: str, created_by: str, content: str
    ) -> DatasetQuery:
        """Create a dataset query."""
        dataset_query = DatasetQuery(
            dataset_id=dataset_id,
            content=content,
            source=DatasetQuerySource.APP,
            source_app_id=None,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=created_by,
        )
        db_session_with_containers.add(dataset_query)
        db_session_with_containers.commit()
        return dataset_query

    @staticmethod
    def create_app_dataset_join(
        db_session_with_containers: Session, dataset_id: str, tenant_id: str, created_by: str
    ) -> AppDatasetJoin:
        """Persist a chat app for the given tenant and return its committed dataset link."""
        app = App(
            tenant_id=tenant_id,
            name=f"app-{uuid4()}",
            mode=AppMode.CHAT,
            icon_type=IconType.EMOJI,
            icon="icon",
            icon_background="#FFFFFF",
            enable_site=True,
            enable_api=True,
            created_by=created_by,
        )
        db_session_with_containers.add(app)
        db_session_with_containers.flush()
        join = AppDatasetJoin(
            app_id=app.id,
            dataset_id=dataset_id,
        )
        db_session_with_containers.add(join)
        db_session_with_containers.commit()
        return join


class TestListVisibleDatasets:
    """
    Integration tests for dataset listing filters and legacy permission policy.

    This test suite covers:
    - Pagination
    - Search functionality
    - Tag filtering
    - Creator filtering
    - Permission-based filtering (ONLY_ME, ALL_TEAM, PARTIAL_TEAM)
    - Role-based filtering (OWNER, DATASET_OPERATOR, NORMAL)
    - include_all flag
    """

    # ==================== Basic Retrieval Tests ====================

    def test_get_datasets_basic_pagination(self, db_session_with_containers: Session) -> None:
        """The first unfiltered page includes all five team datasets and their total."""
        # Arrange
        account, tenant = DatasetRetrievalTestDataFactory.create_account_with_tenant(db_session_with_containers)
        page = 1
        per_page = 20

        for i in range(5):
            DatasetRetrievalTestDataFactory.create_dataset(
                db_session_with_containers,
                tenant_id=tenant.id,
                created_by=account.id,
                name=f"Dataset {i}",
                permission=DatasetPermissionEnum.ALL_TEAM,
            )

        # Act
        datasets, total = _query_visible_datasets(
            db_session_with_containers, tenant_id=tenant.id, page=page, per_page=per_page
        )

        # Assert
        assert len(datasets) == 5
        assert total == 5

    def test_get_datasets_with_search(self, db_session_with_containers: Session) -> None:
        """A lowercase keyword matches the dataset name regardless of case."""
        # Arrange
        account, tenant = DatasetRetrievalTestDataFactory.create_account_with_tenant(db_session_with_containers)
        page = 1
        per_page = 20
        search = "test"

        DatasetRetrievalTestDataFactory.create_dataset(
            db_session_with_containers,
            tenant_id=tenant.id,
            created_by=account.id,
            name="Test Dataset",
            permission=DatasetPermissionEnum.ALL_TEAM,
        )
        DatasetRetrievalTestDataFactory.create_dataset(
            db_session_with_containers,
            tenant_id=tenant.id,
            created_by=account.id,
            name="Another Dataset",
            permission=DatasetPermissionEnum.ALL_TEAM,
        )

        # Act
        datasets, total = _query_visible_datasets(
            db_session_with_containers,
            tenant_id=tenant.id,
            keyword=search,
            page=page,
            per_page=per_page,
        )

        # Assert
        assert len(datasets) == 1
        assert total == 1
        assert datasets[0].name == "Test Dataset"

    def test_get_datasets_with_tag_filtering(self, db_session_with_containers: Session) -> None:
        """Only the dataset targeted by the tag filter is returned and counted."""
        # Arrange
        account, tenant = DatasetRetrievalTestDataFactory.create_account_with_tenant(db_session_with_containers)
        page = 1
        per_page = 20

        dataset_1 = DatasetRetrievalTestDataFactory.create_dataset(
            db_session_with_containers,
            tenant_id=tenant.id,
            created_by=account.id,
            permission=DatasetPermissionEnum.ALL_TEAM,
        )
        DatasetRetrievalTestDataFactory.create_dataset(
            db_session_with_containers,
            tenant_id=tenant.id,
            created_by=account.id,
            permission=DatasetPermissionEnum.ALL_TEAM,
        )

        # Act
        datasets, total = _query_visible_datasets(
            db_session_with_containers,
            tenant_id=tenant.id,
            target_ids=[dataset_1.id],
            page=page,
            per_page=per_page,
        )

        # Assert
        assert len(datasets) == 1
        assert total == 1
        assert datasets[0].id == dataset_1.id

    def test_get_datasets_with_empty_tag_ids(self, db_session_with_containers: Session) -> None:
        """Test get_datasets with empty tag_ids skips tag filtering and returns all matching datasets."""
        # Arrange
        account, tenant = DatasetRetrievalTestDataFactory.create_account_with_tenant(db_session_with_containers)
        page = 1
        per_page = 20
        for i in range(3):
            DatasetRetrievalTestDataFactory.create_dataset(
                db_session_with_containers,
                tenant_id=tenant.id,
                created_by=account.id,
                name=f"dataset-{i}",
                permission=DatasetPermissionEnum.ALL_TEAM,
            )

        # Act
        datasets, total = _query_visible_datasets(
            db_session_with_containers,
            tenant_id=tenant.id,
            page=page,
            per_page=per_page,
        )

        # Assert
        # When tag_ids is empty, tag filtering is skipped, so normal query results are returned
        assert len(datasets) == 3
        assert total == 3

    def test_get_datasets_combines_creator_tag_and_search_filters(self, db_session_with_containers: Session) -> None:
        """Given committed tag bindings, creator and search filters must retain only their shared match."""
        creator, tenant = DatasetRetrievalTestDataFactory.create_account_with_tenant(db_session_with_containers)
        other_creator = DatasetRetrievalTestDataFactory.create_account_in_tenant(db_session_with_containers, tenant)
        matching_dataset = DatasetRetrievalTestDataFactory.create_dataset(
            db_session_with_containers,
            tenant_id=tenant.id,
            created_by=creator.id,
            name="Support Handbook",
            permission=DatasetPermissionEnum.ALL_TEAM,
        )
        other_creator_dataset = DatasetRetrievalTestDataFactory.create_dataset(
            db_session_with_containers,
            tenant_id=tenant.id,
            created_by=other_creator.id,
            name="Support Handbook Archive",
            permission=DatasetPermissionEnum.ALL_TEAM,
        )
        DatasetRetrievalTestDataFactory.create_dataset(
            db_session_with_containers,
            tenant_id=tenant.id,
            created_by=creator.id,
            name="Engineering Handbook",
            permission=DatasetPermissionEnum.ALL_TEAM,
        )
        tag = Tag(tenant_id=tenant.id, type=TagType.KNOWLEDGE, name="support", created_by=creator.id)
        db_session_with_containers.add(tag)
        db_session_with_containers.flush()
        db_session_with_containers.add_all(
            [
                TagBinding(
                    tenant_id=tenant.id,
                    tag_id=tag.id,
                    target_id=matching_dataset.id,
                    created_by=creator.id,
                ),
                TagBinding(
                    tenant_id=tenant.id,
                    tag_id=tag.id,
                    target_id=other_creator_dataset.id,
                    created_by=creator.id,
                ),
            ]
        )
        db_session_with_containers.commit()

        tags = TagRepository(sessionmaker(bind=db_session_with_containers.get_bind(), expire_on_commit=False))
        target_ids = tags.find_target_ids(
            tenant_id=tenant.id,
            tag_type="knowledge",
            tag_ids=[tag.id],
            match_all=True,
        )
        datasets, total = _query_visible_datasets(
            db_session_with_containers,
            page=1,
            per_page=20,
            tenant_id=tenant.id,
            keyword="Support",
            target_ids=target_ids,
            creator_ids=[creator.id],
        )

        assert [dataset.id for dataset in datasets] == [matching_dataset.id]
        assert total == 1

    # ==================== Permission-Based Filtering Tests ====================

    def test_get_datasets_without_user_shows_only_all_team(self, db_session_with_containers: Session) -> None:
        """Test that without user, only ALL_TEAM datasets are shown."""
        # Arrange
        account, tenant = DatasetRetrievalTestDataFactory.create_account_with_tenant(db_session_with_containers)
        page = 1
        per_page = 20

        DatasetRetrievalTestDataFactory.create_dataset(
            db_session_with_containers,
            tenant_id=tenant.id,
            created_by=account.id,
            permission=DatasetPermissionEnum.ALL_TEAM,
        )
        DatasetRetrievalTestDataFactory.create_dataset(
            db_session_with_containers,
            tenant_id=tenant.id,
            created_by=account.id,
            permission=DatasetPermissionEnum.ONLY_ME,
        )

        # Act
        datasets, total = _query_visible_datasets(
            db_session_with_containers, tenant_id=tenant.id, page=page, per_page=per_page
        )

        # Assert
        assert len(datasets) == 1
        assert total == 1

    def test_get_datasets_owner_with_include_all(self, db_session_with_containers: Session) -> None:
        """Test that OWNER with include_all=True sees all datasets."""
        # Arrange
        owner, tenant = DatasetRetrievalTestDataFactory.create_account_with_tenant(
            db_session_with_containers, role=TenantAccountRole.OWNER
        )

        for i, permission in enumerate(
            [DatasetPermissionEnum.ONLY_ME, DatasetPermissionEnum.ALL_TEAM, DatasetPermissionEnum.PARTIAL_TEAM]
        ):
            DatasetRetrievalTestDataFactory.create_dataset(
                db_session_with_containers,
                tenant_id=tenant.id,
                created_by=owner.id,
                name=f"dataset-{i}",
                permission=permission,
            )

        # Act
        datasets, total = _query_visible_datasets(
            db_session_with_containers,
            tenant_id=tenant.id,
            actor=owner,
            include_all=True,
            page=1,
            per_page=20,
        )

        # Assert
        assert len(datasets) == 3
        assert total == 3

    def test_get_datasets_normal_user_only_me_permission(self, db_session_with_containers: Session) -> None:
        """Test that normal user sees ONLY_ME datasets they created."""
        # Arrange
        user, tenant = DatasetRetrievalTestDataFactory.create_account_with_tenant(
            db_session_with_containers, role=TenantAccountRole.NORMAL
        )

        DatasetRetrievalTestDataFactory.create_dataset(
            db_session_with_containers,
            tenant_id=tenant.id,
            created_by=user.id,
            permission=DatasetPermissionEnum.ONLY_ME,
        )

        # Act
        datasets, total = _query_visible_datasets(
            db_session_with_containers,
            tenant_id=tenant.id,
            actor=user,
            page=1,
            per_page=20,
        )

        # Assert
        assert len(datasets) == 1
        assert total == 1

    def test_get_datasets_normal_user_all_team_permission(self, db_session_with_containers: Session) -> None:
        """Test that normal user sees ALL_TEAM datasets."""
        # Arrange
        user, tenant = DatasetRetrievalTestDataFactory.create_account_with_tenant(
            db_session_with_containers, role=TenantAccountRole.NORMAL
        )
        owner = DatasetRetrievalTestDataFactory.create_account_in_tenant(
            db_session_with_containers, tenant, role=TenantAccountRole.OWNER
        )

        DatasetRetrievalTestDataFactory.create_dataset(
            db_session_with_containers,
            tenant_id=tenant.id,
            created_by=owner.id,
            permission=DatasetPermissionEnum.ALL_TEAM,
        )

        # Act
        datasets, total = _query_visible_datasets(
            db_session_with_containers,
            tenant_id=tenant.id,
            actor=user,
            page=1,
            per_page=20,
        )

        # Assert
        assert len(datasets) == 1
        assert total == 1

    def test_get_datasets_normal_user_partial_team_with_permission(self, db_session_with_containers: Session) -> None:
        """Test that normal user sees PARTIAL_TEAM datasets they have permission for."""
        # Arrange
        user, tenant = DatasetRetrievalTestDataFactory.create_account_with_tenant(
            db_session_with_containers, role=TenantAccountRole.NORMAL
        )
        owner = DatasetRetrievalTestDataFactory.create_account_in_tenant(
            db_session_with_containers, tenant, role=TenantAccountRole.OWNER
        )

        dataset = DatasetRetrievalTestDataFactory.create_dataset(
            db_session_with_containers,
            tenant_id=tenant.id,
            created_by=owner.id,
            permission=DatasetPermissionEnum.PARTIAL_TEAM,
        )
        DatasetRetrievalTestDataFactory.create_dataset_permission(
            db_session_with_containers, dataset.id, tenant.id, user.id
        )

        # Act
        datasets, total = _query_visible_datasets(
            db_session_with_containers,
            tenant_id=tenant.id,
            actor=user,
            page=1,
            per_page=20,
        )

        # Assert
        assert len(datasets) == 1
        assert total == 1

    def test_get_datasets_dataset_operator_with_permissions(self, db_session_with_containers: Session) -> None:
        """Test that DATASET_OPERATOR only sees datasets they have explicit permission for."""
        # Arrange
        operator, tenant = DatasetRetrievalTestDataFactory.create_account_with_tenant(
            db_session_with_containers, role=TenantAccountRole.DATASET_OPERATOR
        )
        owner = DatasetRetrievalTestDataFactory.create_account_in_tenant(
            db_session_with_containers, tenant, role=TenantAccountRole.OWNER
        )

        dataset = DatasetRetrievalTestDataFactory.create_dataset(
            db_session_with_containers,
            tenant_id=tenant.id,
            created_by=owner.id,
            permission=DatasetPermissionEnum.ONLY_ME,
        )
        DatasetRetrievalTestDataFactory.create_dataset_permission(
            db_session_with_containers, dataset.id, tenant.id, operator.id
        )

        # Act
        datasets, total = _query_visible_datasets(
            db_session_with_containers,
            tenant_id=tenant.id,
            actor=operator,
            page=1,
            per_page=20,
        )

        # Assert
        assert len(datasets) == 1
        assert total == 1

    def test_get_datasets_dataset_operator_without_permissions(self, db_session_with_containers: Session) -> None:
        """Test that DATASET_OPERATOR without permissions returns empty result."""
        # Arrange
        operator, tenant = DatasetRetrievalTestDataFactory.create_account_with_tenant(
            db_session_with_containers, role=TenantAccountRole.DATASET_OPERATOR
        )
        owner = DatasetRetrievalTestDataFactory.create_account_in_tenant(
            db_session_with_containers, tenant, role=TenantAccountRole.OWNER
        )
        DatasetRetrievalTestDataFactory.create_dataset(
            db_session_with_containers,
            tenant_id=tenant.id,
            created_by=owner.id,
            permission=DatasetPermissionEnum.ALL_TEAM,
        )

        # Act
        datasets, total = _query_visible_datasets(
            db_session_with_containers,
            tenant_id=tenant.id,
            actor=operator,
            page=1,
            per_page=20,
        )

        # Assert
        assert datasets == []
        assert total == 0


class TestGetDatasetForTenant:
    def test_get_dataset_success(self, db_session_with_containers: Session) -> None:
        """A stored dataset is visible by ID only to its tenant."""
        # Arrange
        account, tenant = DatasetRetrievalTestDataFactory.create_account_with_tenant(db_session_with_containers)
        dataset = DatasetRetrievalTestDataFactory.create_dataset(
            db_session_with_containers, tenant_id=tenant.id, created_by=account.id
        )

        # Act
        result = get_dataset_for_tenant(db_session_with_containers, tenant_id=tenant.id, dataset_id=dataset.id)

        # Assert
        assert result is not None
        assert result.id == dataset.id
        assert get_dataset_for_tenant(db_session_with_containers, tenant_id=str(uuid4()), dataset_id=dataset.id) is None

    def test_get_dataset_not_found(self, db_session_with_containers: Session) -> None:
        """An unknown dataset ID returns no result."""
        # Arrange
        tenant_id = str(uuid4())
        dataset_id = str(uuid4())

        # Act
        result = get_dataset_for_tenant(db_session_with_containers, tenant_id=tenant_id, dataset_id=dataset_id)

        # Assert
        assert result is None


class TestListDatasetsByIds:
    def test_get_datasets_by_ids_success(self, db_session_with_containers: Session) -> None:
        """A mixed-tenant ID list returns and counts only datasets from the requested tenant."""
        # Arrange
        account, tenant = DatasetRetrievalTestDataFactory.create_account_with_tenant(db_session_with_containers)
        datasets = [
            DatasetRetrievalTestDataFactory.create_dataset(
                db_session_with_containers, tenant_id=tenant.id, created_by=account.id
            )
            for _ in range(3)
        ]
        dataset_ids = [dataset.id for dataset in datasets]
        other_account, other_tenant = DatasetRetrievalTestDataFactory.create_account_with_tenant(
            db_session_with_containers
        )
        other_dataset = DatasetRetrievalTestDataFactory.create_dataset(
            db_session_with_containers, tenant_id=other_tenant.id, created_by=other_account.id
        )

        # Act
        result_datasets, total = list_datasets_by_ids(
            db_session_with_containers, tenant_id=tenant.id, dataset_ids=[*dataset_ids, other_dataset.id]
        )

        # Assert
        assert len(result_datasets) == 3
        assert total == 3
        assert {dataset.id for dataset in result_datasets} == set(dataset_ids)

    def test_get_datasets_by_ids_empty_list(self, db_session_with_containers: Session) -> None:
        """Test get_datasets_by_ids with empty list returns empty result."""
        # Arrange
        tenant_id = str(uuid4())
        dataset_ids: list[str] = []

        # Act
        datasets, total = list_datasets_by_ids(db_session_with_containers, tenant_id=tenant_id, dataset_ids=dataset_ids)

        # Assert
        assert datasets == []
        assert total == 0


class TestGetDatasetProcessRules:
    def test_get_process_rules_with_existing_rule(self, db_session_with_containers: Session) -> None:
        """A saved custom rule retains its mode and segmentation settings on read."""
        # Arrange
        account, tenant = DatasetRetrievalTestDataFactory.create_account_with_tenant(db_session_with_containers)
        dataset = DatasetRetrievalTestDataFactory.create_dataset(
            db_session_with_containers, tenant_id=tenant.id, created_by=account.id
        )

        rules_data = {
            "pre_processing_rules": [{"id": "remove_extra_spaces", "enabled": True}],
            "segmentation": {"delimiter": "\n", "max_tokens": 500},
        }
        db_session_with_containers.add(
            DatasetProcessRule(
                dataset_id=dataset.id,
                created_by=account.id,
                mode=ProcessRuleMode.CUSTOM,
                rules=json.dumps(rules_data),
            )
        )
        db_session_with_containers.commit()

        # Act
        mode, rules = get_dataset_process_rules(db_session_with_containers, tenant_id=tenant.id, dataset_id=dataset.id)

        # Assert
        assert mode == ProcessRuleMode.CUSTOM
        assert rules == rules_data

    def test_get_process_rules_without_existing_rule(self, db_session_with_containers: Session) -> None:
        """Test retrieval of process rules when no rule exists (returns defaults)."""
        # Arrange
        account, tenant = DatasetRetrievalTestDataFactory.create_account_with_tenant(db_session_with_containers)
        dataset = DatasetRetrievalTestDataFactory.create_dataset(
            db_session_with_containers, tenant_id=tenant.id, created_by=account.id
        )

        # Act
        mode, rules = get_dataset_process_rules(db_session_with_containers, tenant_id=tenant.id, dataset_id=dataset.id)

        # Assert
        defaults = default_document_process_rules()
        assert mode == defaults["mode"]
        assert rules == defaults["rules"]


class TestListDatasetQueries:
    def test_get_dataset_queries_success(self, db_session_with_containers: Session) -> None:
        """Query history returns all three queries for the requested dataset."""
        # Arrange
        account, tenant = DatasetRetrievalTestDataFactory.create_account_with_tenant(db_session_with_containers)
        dataset = DatasetRetrievalTestDataFactory.create_dataset(
            db_session_with_containers, tenant_id=tenant.id, created_by=account.id
        )
        page = 1
        per_page = 20

        for i in range(3):
            DatasetRetrievalTestDataFactory.create_dataset_query(
                db_session_with_containers,
                dataset_id=dataset.id,
                created_by=account.id,
                content=f"query-{i}",
            )

        # Act
        queries, total = list_dataset_queries(
            db_session_with_containers,
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            page=page,
            per_page=per_page,
        )

        # Assert
        assert len(queries) == 3
        assert total == 3
        assert all(query.dataset_id == dataset.id for query in queries)

    def test_get_dataset_queries_empty_result(self, db_session_with_containers: Session) -> None:
        """A dataset without queries has an empty history and a zero total."""
        # Arrange
        account, tenant = DatasetRetrievalTestDataFactory.create_account_with_tenant(db_session_with_containers)
        dataset = DatasetRetrievalTestDataFactory.create_dataset(
            db_session_with_containers, tenant_id=tenant.id, created_by=account.id
        )
        page = 1
        per_page = 20

        # Act
        queries, total = list_dataset_queries(
            db_session_with_containers,
            tenant_id=tenant.id,
            dataset_id=dataset.id,
            page=page,
            per_page=per_page,
        )

        # Assert
        assert queries == []
        assert total == 0


class TestListRelatedApps:
    def test_get_related_apps_success(self, db_session_with_containers: Session) -> None:
        """A dataset linked to two apps returns both links."""
        # Arrange
        account, tenant = DatasetRetrievalTestDataFactory.create_account_with_tenant(db_session_with_containers)
        dataset = DatasetRetrievalTestDataFactory.create_dataset(
            db_session_with_containers, tenant_id=tenant.id, created_by=account.id
        )

        for _ in range(2):
            DatasetRetrievalTestDataFactory.create_app_dataset_join(
                db_session_with_containers, dataset.id, tenant.id, account.id
            )

        # Act
        result = list_related_apps(db_session_with_containers, tenant_id=tenant.id, dataset_id=dataset.id)

        # Assert
        assert len(result) == 2
        assert all(join.dataset_id == dataset.id for join in result)

    def test_get_related_apps_empty_result(self, db_session_with_containers: Session) -> None:
        """A dataset without linked apps returns an empty list."""
        # Arrange
        account, tenant = DatasetRetrievalTestDataFactory.create_account_with_tenant(db_session_with_containers)
        dataset = DatasetRetrievalTestDataFactory.create_dataset(
            db_session_with_containers, tenant_id=tenant.id, created_by=account.id
        )

        # Act
        result = list_related_apps(db_session_with_containers, tenant_id=tenant.id, dataset_id=dataset.id)

        # Assert
        assert result == []


def test_query_history_invalid_image_uuid_is_readable(db_session_with_containers: Session) -> None:
    """PostgreSQL must never receive invalid UUIDs while reading legacy query records."""
    from datetime import datetime

    from sqlalchemy import select

    from extensions.storage.storage_type import StorageType
    from models.model import UploadFile
    from services.knowledge.dataset_read_service import get_dataset_queries

    session = db_session_with_containers
    account, tenant = DatasetRetrievalTestDataFactory.create_account_with_tenant(session)
    dataset = DatasetRetrievalTestDataFactory.create_dataset(session, tenant_id=tenant.id, created_by=account.id)
    upload = UploadFile(
        tenant_id=tenant.id,
        storage_type=StorageType.LOCAL,
        key="test.png",
        name="test.png",
        size=10,
        extension="png",
        mime_type="image/png",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=account.id,
        created_at=datetime(2026, 1, 1),
        used=True,
    )
    session.add(upload)
    session.flush()
    content = json.dumps(
        [
            {"content_type": "text_query", "content": "example"},
            {"content_type": "image_query", "content": ""},
            {"content_type": "image_query", "content": "not-a-uuid"},
            {"content_type": "image_query", "content": upload.id},
        ]
    )
    query = DatasetRetrievalTestDataFactory.create_dataset_query(
        session,
        dataset_id=dataset.id,
        created_by=account.id,
        content=content,
    )
    result = get_dataset_queries(query, session=session)
    assert [row["content"] for row in result] == ["example", "", "not-a-uuid", upload.id]
    assert result[1]["file_info"] is None
    assert result[2]["file_info"] is None
    assert result[3]["file_info"]["id"] == upload.id
    assert session.scalar(select(DatasetQuery.content).where(DatasetQuery.id == query.id)) == content
