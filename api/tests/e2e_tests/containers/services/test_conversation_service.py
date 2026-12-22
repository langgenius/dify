from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from enums import IconType
from models import TenantAccountRole
from models.account import Account, Tenant, TenantAccountJoin
from models.enums import ConversationFromSource, ConversationStatus, EndUserType, InvokeFrom
from models.model import App, AppMode, Conversation, EndUser
from services.conversation_service import ConversationService
from services.errors.conversation import ConversationNotExistsError


class ConversationServiceIntegrationTestDataFactory:
    @staticmethod
    def create_app_and_account(db_session_with_containers: Session) -> tuple[App, Account]:
        """Persist a workspace and return its chat app and owner in the supplied session."""
        tenant = Tenant(name=f"Tenant {uuid4()}")
        db_session_with_containers.add(tenant)
        db_session_with_containers.flush()

        account = Account(
            name=f"Account {uuid4()}",
            email=f"conversation_{uuid4()}@example.com",
            password="hashed-password",
            password_salt="salt",
            interface_language="en-US",
            timezone="UTC",
        )
        db_session_with_containers.add(account)
        db_session_with_containers.flush()

        tenant_join = TenantAccountJoin(
            tenant_id=tenant.id,
            account_id=account.id,
            role=TenantAccountRole.OWNER,
            current=True,
        )
        db_session_with_containers.add(tenant_join)
        db_session_with_containers.flush()

        app = App(
            tenant_id=tenant.id,
            name=f"App {uuid4()}",
            description="",
            mode=AppMode.CHAT,
            icon_type=IconType.EMOJI,
            icon="bot",
            icon_background="#FFFFFF",
            enable_site=False,
            enable_api=True,
            api_rpm=100,
            api_rph=100,
            is_demo=False,
            is_public=False,
            is_universal=False,
            created_by=account.id,
            updated_by=account.id,
        )
        db_session_with_containers.add(app)
        db_session_with_containers.commit()

        return app, account

    @staticmethod
    def create_end_user(db_session_with_containers: Session, app: App) -> EndUser:
        """Return a distinct, persisted API end user for an existing app."""
        end_user = EndUser(
            tenant_id=app.tenant_id,
            app_id=app.id,
            type=EndUserType.SERVICE_API,
            external_user_id=f"external-{uuid4()}",
            name="End User",
            _is_anonymous=False,
            session_id=f"session-{uuid4()}",
        )
        db_session_with_containers.add(end_user)
        db_session_with_containers.commit()
        return end_user

    @staticmethod
    def create_conversation(
        db_session_with_containers: Session,
        app: App,
        user: Account | EndUser,
    ) -> Conversation:
        """Persist a conversation with the invocation source and owner fields for this actor."""
        is_end_user = isinstance(user, EndUser)
        conversation = Conversation(
            app_id=app.id,
            app_model_config_id=None,
            model_provider=None,
            model_id="",
            override_model_configs=None,
            mode=app.mode,
            name=f"Conversation {uuid4()}",
            summary="",
            _inputs={},
            introduction="",
            system_instruction="",
            system_instruction_tokens=0,
            status=ConversationStatus.NORMAL,
            invoke_from=InvokeFrom.SERVICE_API if is_end_user else InvokeFrom.EXPLORE,
            from_source=ConversationFromSource.API if is_end_user else ConversationFromSource.CONSOLE,
            from_end_user_id=user.id if is_end_user else None,
            from_account_id=None if is_end_user else user.id,
            dialogue_count=0,
            is_deleted=False,
        )
        conversation.inputs = {}

        db_session_with_containers.add(conversation)
        db_session_with_containers.commit()
        return conversation


class TestConversationServiceRetrieval:
    """Check conversation visibility for console accounts and API end users."""

    def test_get_conversation_success(self, db_session_with_containers: Session) -> None:
        """An account can retrieve its conversation until it is soft-deleted."""
        # Arrange
        app_model, user = ConversationServiceIntegrationTestDataFactory.create_app_and_account(
            db_session_with_containers
        )
        conversation = ConversationServiceIntegrationTestDataFactory.create_conversation(
            db_session_with_containers,
            app_model,
            user,
        )

        # Act
        result = ConversationService.get_conversation(
            app_model=app_model, conversation_id=conversation.id, user=user, session=db_session_with_containers
        )

        # Assert
        assert result == conversation

        conversation.is_deleted = True
        db_session_with_containers.flush()
        with pytest.raises(ConversationNotExistsError):
            ConversationService.get_conversation(
                app_model=app_model, conversation_id=conversation.id, user=user, session=db_session_with_containers
            )

    def test_get_conversation_not_found(self, db_session_with_containers: Session) -> None:
        """An unknown ID raises ConversationNotExistsError even for the app owner."""
        # Arrange
        app_model, user = ConversationServiceIntegrationTestDataFactory.create_app_and_account(
            db_session_with_containers
        )

        # Act & Assert
        with pytest.raises(ConversationNotExistsError):
            ConversationService.get_conversation(
                app_model=app_model,
                conversation_id=str(uuid4()),
                user=user,
                session=db_session_with_containers,
            )

    def test_get_conversation_for_end_user(self, db_session_with_containers: Session) -> None:
        """Only the owning end user can retrieve an API conversation within the same app."""
        # Arrange
        app_model, _ = ConversationServiceIntegrationTestDataFactory.create_app_and_account(db_session_with_containers)
        end_user = ConversationServiceIntegrationTestDataFactory.create_end_user(db_session_with_containers, app_model)

        # Conversation created by end user via API
        conversation = ConversationServiceIntegrationTestDataFactory.create_conversation(
            db_session_with_containers,
            app_model,
            end_user,
        )

        # Act
        result = ConversationService.get_conversation(
            app_model=app_model,
            conversation_id=conversation.id,
            user=end_user,
            session=db_session_with_containers,
        )

        # Assert
        assert result == conversation

        other_user = ConversationServiceIntegrationTestDataFactory.create_end_user(
            db_session_with_containers, app_model
        )
        with pytest.raises(ConversationNotExistsError):
            ConversationService.get_conversation(
                app_model=app_model,
                conversation_id=conversation.id,
                user=other_user,
                session=db_session_with_containers,
            )
