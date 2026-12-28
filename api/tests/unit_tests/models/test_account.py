from collections.abc import Callable
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from libs.password import valid_password
from models.account import Account, AccountStatus, Tenant, TenantAccountJoin, TenantAccountRole, TenantCustomConfigDict


class TestAccountModelValidation:
    """Test suite for Account model validation and basic operations."""

    def test_account_is_password_set_property(self) -> None:
        """Test the is_password_set property."""
        # Arrange
        account_with_password = Account(
            name="User With Password",
            email="withpass@example.com",
            password="hashed_password",
        )
        account_without_password = Account(
            name="User Without Password",
            email="nopass@example.com",
        )

        # Assert
        assert account_with_password.is_password_set
        assert not account_without_password.is_password_set

    def test_account_default_status(self) -> None:
        """Test that account has default status of 'active'."""
        # Arrange & Act
        account = Account(
            name="Test User",
            email="test@example.com",
        )

        # Assert
        assert account.status == AccountStatus.ACTIVE

    def test_account_get_status_method(self) -> None:
        """Test the get_status method returns AccountStatus enum."""
        # Arrange
        account = Account(
            name="Test User",
            email="test@example.com",
            status=AccountStatus.PENDING,
        )

        # Act
        status = account.get_status()

        # Assert
        assert status == AccountStatus.PENDING
        assert isinstance(status, AccountStatus)


class TestValidPassword:
    """Password format rules."""

    def test_valid_password_with_correct_format(self) -> None:
        """Test password validation with correct format."""
        # Arrange
        valid_passwords = [
            "Password123",
            "Test1234",
            "MySecure1Pass",
            "abcdefgh1",
        ]

        # Act & Assert
        for password in valid_passwords:
            result = valid_password(password)
            assert result == password


class TestTenantRelationshipIntegrity:
    """Test suite for tenant relationship integrity."""

    def test_account_current_tenant_id_property(self) -> None:
        """Test the current_tenant_id property."""
        # Arrange
        account = Account(
            name="Test User",
            email="test@example.com",
        )
        tenant = Tenant(name="Test Tenant")
        tenant.id = str(uuid4())

        # Act - with tenant
        account._current_tenant = tenant
        tenant_id = account.current_tenant_id

        # Assert
        assert tenant_id == tenant.id

        # Act - without tenant
        account._current_tenant = None
        tenant_id_none = account.current_tenant_id

        # Assert
        assert tenant_id_none is None

    def test_current_tenant_is_read_only(self) -> None:
        """current_tenant has no setter, so tenant switching cannot open a hidden session."""
        account = Account(name="Test User", email="test@example.com")
        tenant = Tenant(name="Test Tenant")

        with pytest.raises(AttributeError):
            account.current_tenant = tenant  # type: ignore[misc]

    @pytest.mark.parametrize("sqlite_session", [(Account, Tenant, TenantAccountJoin)], indirect=True)
    def test_set_current_tenant_with_session_uses_caller_session(self, sqlite_session: Session) -> None:
        account = Account(name="Test User", email="test@example.com")
        account.id = str(uuid4())
        tenant = Tenant(name="Test Tenant")
        tenant.id = str(uuid4())
        decoy_tenant = Tenant(name="Decoy Tenant")
        decoy_tenant.id = str(uuid4())
        sqlite_session.add_all(
            [
                account,
                tenant,
                decoy_tenant,
                TenantAccountJoin(
                    tenant_id=tenant.id,
                    account_id=account.id,
                    role=TenantAccountRole.OWNER,
                ),
                TenantAccountJoin(
                    tenant_id=decoy_tenant.id,
                    account_id=account.id,
                    role=TenantAccountRole.NORMAL,
                ),
            ]
        )
        sqlite_session.flush()

        account.set_current_tenant_with_session(tenant, session=sqlite_session)

        assert account.current_tenant is tenant
        assert account.role == TenantAccountRole.OWNER

    @pytest.mark.parametrize("sqlite_session", [(Account, Tenant, TenantAccountJoin)], indirect=True)
    def test_set_tenant_id_with_session_uses_caller_session(self, sqlite_session: Session) -> None:
        account = Account(name="Test User", email="test@example.com")
        account.id = str(uuid4())
        decoy_account = Account(name="Decoy User", email="decoy@example.com")
        decoy_account.id = str(uuid4())
        tenant = Tenant(name="Test Tenant")
        tenant.id = str(uuid4())
        sqlite_session.add_all(
            [
                account,
                decoy_account,
                tenant,
                TenantAccountJoin(
                    tenant_id=tenant.id,
                    account_id=account.id,
                    role=TenantAccountRole.ADMIN,
                ),
                TenantAccountJoin(
                    tenant_id=tenant.id,
                    account_id=decoy_account.id,
                    role=TenantAccountRole.OWNER,
                ),
            ]
        )
        sqlite_session.flush()

        account.set_tenant_id_with_session(tenant.id, session=sqlite_session)

        assert account.current_tenant is tenant
        assert account.role == TenantAccountRole.ADMIN


class TestAccountRolePermissions:
    @pytest.fixture(autouse=True)
    def _rbac_disabled(self, config_overrides: Callable[..., None]) -> None:
        config_overrides(RBAC_ENABLED=False)

    """Test suite for account role permissions."""

    def test_is_admin_or_owner_with_admin_role(self) -> None:
        """Test is_admin_or_owner property with admin role."""
        # Arrange
        account = Account(
            name="Test User",
            email="test@example.com",
        )
        account.role = TenantAccountRole.ADMIN

        assert account.is_admin_or_owner

    def test_is_admin_or_owner_with_rbac_enabled(self, config_overrides: Callable[..., None]) -> None:
        account = Account(name="Test User", email="test@example.com")
        account.role = TenantAccountRole.NORMAL

        config_overrides(RBAC_ENABLED=True)
        assert account.is_admin_or_owner

    def test_is_admin_or_owner_with_owner_role(self) -> None:
        """Test is_admin_or_owner property with owner role."""
        # Arrange
        account = Account(
            name="Test User",
            email="test@example.com",
        )
        account.role = TenantAccountRole.OWNER

        # Act & Assert
        assert account.is_admin_or_owner

    def test_is_admin_or_owner_with_normal_role(self) -> None:
        """Test is_admin_or_owner property with normal role."""
        # Arrange
        account = Account(
            name="Test User",
            email="test@example.com",
        )
        account.role = TenantAccountRole.NORMAL

        # Act & Assert
        assert not account.is_admin_or_owner

    def test_is_admin_property(self) -> None:
        """Test is_admin property."""
        # Arrange
        admin_account = Account(name="Admin", email="admin@example.com")
        admin_account.role = TenantAccountRole.ADMIN

        owner_account = Account(name="Owner", email="owner@example.com")
        owner_account.role = TenantAccountRole.OWNER

        assert admin_account.is_admin
        assert not owner_account.is_admin

    def test_is_admin_with_rbac_enabled(self, config_overrides: Callable[..., None]) -> None:
        account = Account(name="Test User", email="test@example.com")
        account.role = TenantAccountRole.NORMAL

        config_overrides(RBAC_ENABLED=True)
        assert account.is_admin

    def test_has_edit_permission_with_editing_roles(self) -> None:
        """Test has_edit_permission property with roles that have edit permission."""
        # Arrange
        roles_with_edit = [
            TenantAccountRole.OWNER,
            TenantAccountRole.ADMIN,
            TenantAccountRole.EDITOR,
        ]

        for role in roles_with_edit:
            account = Account(name="Test User", email=f"test_{role}@example.com")
            account.role = role

            assert account.has_edit_permission, f"Role {role} should have edit permission"

    def test_has_edit_permission_with_rbac_enabled(self, config_overrides: Callable[..., None]) -> None:
        account = Account(name="Test User", email="test@example.com")
        account.role = TenantAccountRole.NORMAL

        config_overrides(RBAC_ENABLED=True)
        assert account.has_edit_permission

    def test_has_edit_permission_without_editing_roles(self) -> None:
        """Test has_edit_permission property with roles that don't have edit permission."""
        # Arrange
        roles_without_edit = [
            TenantAccountRole.NORMAL,
            TenantAccountRole.DATASET_OPERATOR,
        ]

        for role in roles_without_edit:
            account = Account(name="Test User", email=f"test_{role}@example.com")
            account.role = role

            assert not account.has_edit_permission, f"Role {role} should not have edit permission"

    def test_is_dataset_editor_property(self) -> None:
        """Test is_dataset_editor property."""
        # Arrange
        dataset_roles = [
            TenantAccountRole.OWNER,
            TenantAccountRole.ADMIN,
            TenantAccountRole.EDITOR,
            TenantAccountRole.DATASET_OPERATOR,
        ]

        for role in dataset_roles:
            account = Account(name="Test User", email=f"test_{role}@example.com")
            account.role = role

            assert account.is_dataset_editor, f"Role {role} should have dataset edit permission"

        # Test normal role doesn't have dataset edit permission
        normal_account = Account(name="Normal User", email="normal@example.com")
        normal_account.role = TenantAccountRole.NORMAL
        assert not normal_account.is_dataset_editor

    def test_is_dataset_editor_with_rbac_enabled(self, config_overrides: Callable[..., None]) -> None:
        account = Account(name="Test User", email="test@example.com")
        account.role = TenantAccountRole.NORMAL

        config_overrides(RBAC_ENABLED=True)
        assert account.is_dataset_editor

    def test_is_dataset_operator_property(self) -> None:
        """Test is_dataset_operator property."""
        # Arrange
        dataset_operator = Account(name="Dataset Operator", email="operator@example.com")
        dataset_operator.role = TenantAccountRole.DATASET_OPERATOR

        normal_account = Account(name="Normal User", email="normal@example.com")
        normal_account.role = TenantAccountRole.NORMAL

        assert dataset_operator.is_dataset_operator
        assert not normal_account.is_dataset_operator

    def test_is_dataset_operator_with_rbac_enabled(self, config_overrides: Callable[..., None]) -> None:
        account = Account(name="Test User", email="test@example.com")
        account.role = TenantAccountRole.NORMAL

        config_overrides(RBAC_ENABLED=True)
        assert account.is_dataset_operator

    def test_current_role_property(self) -> None:
        """Test current_role property."""
        # Arrange
        account = Account(name="Test User", email="test@example.com")
        account.role = TenantAccountRole.EDITOR

        # Act
        current_role = account.current_role

        # Assert
        assert current_role == TenantAccountRole.EDITOR


class TestTenantAccountJoinModel:
    """Test suite for TenantAccountJoin model."""

    def test_tenant_account_join_default_values(self) -> None:
        """Test default values for TenantAccountJoin."""
        # Arrange
        tenant_id = str(uuid4())
        account_id = str(uuid4())

        # Act
        join = TenantAccountJoin(
            tenant_id=tenant_id,
            account_id=account_id,
        )

        # Assert
        assert join.current is False  # Default value
        assert join.role == "normal"  # Default value
        assert join.invited_by is None  # Default value


class TestTenantModel:
    """Test suite for Tenant model."""

    def test_tenant_creation(self) -> None:
        """Test creating a Tenant."""
        # Arrange & Act
        tenant = Tenant(name="Test Workspace")

        # Assert
        assert tenant.name == "Test Workspace"
        assert tenant.status == "normal"  # Default value
        assert tenant.plan == "basic"  # Default value

    def test_tenant_custom_config_dict_property(self) -> None:
        """Test custom_config_dict property getter."""
        # Arrange
        tenant = Tenant(name="Test Workspace")
        tenant.custom_config = '{"remove_webapp_brand": true, "replace_webapp_logo": "value"}'

        # Act
        result = tenant.custom_config_dict

        # Assert
        assert result["remove_webapp_brand"] is True
        assert result["replace_webapp_logo"] == "value"

    def test_tenant_custom_config_dict_property_empty(self) -> None:
        """Test custom_config_dict property with empty config."""
        # Arrange
        tenant = Tenant(name="Test Workspace")
        tenant.custom_config = None

        # Act
        result = tenant.custom_config_dict

        # Assert
        assert result == {}

    def test_tenant_custom_config_dict_setter(self) -> None:
        """Test custom_config_dict property setter."""
        # Arrange
        tenant = Tenant(name="Test Workspace")
        config: TenantCustomConfigDict = {"remove_webapp_brand": True, "replace_webapp_logo": "value"}

        # Act
        tenant.custom_config_dict = config

        # Assert
        assert tenant.custom_config == '{"remove_webapp_brand": true, "replace_webapp_logo": "value"}'


class TestTenantStatusEnum:
    """Test suite for TenantStatus enum."""

    def test_tenant_status_enum_values(self) -> None:
        """Test TenantStatus enum values."""
        # Arrange & Act
        from models.account import TenantStatus

        # Assert
        assert TenantStatus.NORMAL == "normal"
        assert TenantStatus.ARCHIVE == "archive"
