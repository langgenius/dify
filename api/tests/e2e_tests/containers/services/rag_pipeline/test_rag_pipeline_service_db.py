"""PostgreSQL integration tests for workspace template updates and deletes."""

from collections.abc import Generator
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker

from models import Account, Tenant
from models.dataset import PipelineCustomizedTemplate
from repositories.knowledge.rag_pipeline.pipeline_template_repository import WorkspaceTemplateRepository
from services.entities.knowledge_entities.rag_pipeline_entities import IconInfo
from services.errors.rag_pipeline import PipelineTemplateNameConflictError, RagPipelineResourceNotFoundError


def _make_account(session: Session, account_id: str, tenant_id: str) -> Account:
    account = Account(name="Test User", email=f"{account_id}@example.com")
    account.id = account_id
    tenant = Tenant(name="Test Tenant")
    tenant.id = tenant_id
    session.add_all([account, tenant])
    session.flush()
    return account


class TestUpdateCustomizedPipelineTemplate:
    """Integration tests for WorkspaceTemplateRepository.update."""

    @pytest.fixture(autouse=True)
    def _auto_rollback(self, db_session_with_containers: Session) -> Generator[None]:
        yield
        db_session_with_containers.rollback()

    def _create_template(
        self, db_session: Session, tenant_id: str, created_by: str, name: str = "Template"
    ) -> PipelineCustomizedTemplate:
        template = PipelineCustomizedTemplate(
            tenant_id=tenant_id,
            name=name,
            description="Original description",
            chunk_structure="fixed_size",
            icon={"type": "emoji", "value": "📄"},
            position=1,
            yaml_content="{}",
            install_count=0,
            language="en-US",
            created_by=created_by,
        )
        db_session.add(template)
        db_session.flush()
        return template

    def test_update_template_succeeds(self, db_session_with_containers: Session) -> None:
        """A committed update persists the new name and description."""
        tenant_id = str(uuid4())
        created_by = str(uuid4())
        template = self._create_template(db_session_with_containers, tenant_id, created_by)
        db_session_with_containers.flush()

        account = _make_account(db_session_with_containers, created_by, tenant_id)

        db_session_with_containers.commit()
        repository = WorkspaceTemplateRepository(sessionmaker(bind=db_session_with_containers.get_bind()))
        repository.update(
            tenant_id,
            template.id,
            actor_id=account.id,
            name="Updated Name",
            description="Updated description",
            icon=IconInfo(icon="🔥"),
        )
        db_session_with_containers.refresh(template)
        assert template.name == "Updated Name"
        assert template.description == "Updated description"

    def test_update_template_raises_when_not_found(self, db_session_with_containers: Session) -> None:
        """Updating a missing template raises the domain not-found error."""
        tenant_id = str(uuid4())
        account = _make_account(db_session_with_containers, str(uuid4()), tenant_id)

        db_session_with_containers.commit()
        repository = WorkspaceTemplateRepository(sessionmaker(bind=db_session_with_containers.get_bind()))
        with pytest.raises(RagPipelineResourceNotFoundError, match="Customized pipeline template not found"):
            repository.update(
                tenant_id,
                str(uuid4()),
                actor_id=account.id,
                name="New Name",
                description="desc",
                icon=IconInfo(icon="📄"),
            )

    def test_update_template_raises_on_duplicate_name(self, db_session_with_containers: Session) -> None:
        """Renaming to a name already used in this workspace raises a domain conflict."""
        tenant_id = str(uuid4())
        created_by = str(uuid4())
        template1 = self._create_template(db_session_with_containers, tenant_id, created_by, name="Original")
        self._create_template(db_session_with_containers, tenant_id, created_by, name="Duplicate")
        db_session_with_containers.flush()

        account = _make_account(db_session_with_containers, created_by, tenant_id)

        db_session_with_containers.commit()
        repository = WorkspaceTemplateRepository(sessionmaker(bind=db_session_with_containers.get_bind()))
        with pytest.raises(PipelineTemplateNameConflictError):
            repository.update(
                tenant_id,
                template1.id,
                actor_id=account.id,
                name="Duplicate",
                description="desc",
                icon=IconInfo(icon="📄"),
            )


class TestDeleteCustomizedPipelineTemplate:
    """Integration tests for WorkspaceTemplateRepository.delete."""

    @pytest.fixture(autouse=True)
    def _auto_rollback(self, db_session_with_containers: Session) -> Generator[None]:
        yield
        db_session_with_containers.rollback()

    def _create_template(self, db_session: Session, tenant_id: str, created_by: str) -> PipelineCustomizedTemplate:
        template = PipelineCustomizedTemplate(
            tenant_id=tenant_id,
            name=f"Template {uuid4()}",
            description="Description",
            chunk_structure="fixed_size",
            icon={"type": "emoji", "value": "📄"},
            position=1,
            yaml_content="{}",
            install_count=0,
            language="en-US",
            created_by=created_by,
        )
        db_session.add(template)
        db_session.flush()
        return template

    def test_delete_template_succeeds(self, db_session_with_containers: Session) -> None:
        """A committed delete removes the template from the database."""
        tenant_id = str(uuid4())
        created_by = str(uuid4())
        template = self._create_template(db_session_with_containers, tenant_id, created_by)
        template_id = template.id
        db_session_with_containers.flush()

        db_session_with_containers.commit()
        repository = WorkspaceTemplateRepository(sessionmaker(bind=db_session_with_containers.get_bind()))
        repository.delete(tenant_id, template_id)

        # Verify the record is deleted within the same context
        from sqlalchemy import select

        remaining = db_session_with_containers.scalar(
            select(PipelineCustomizedTemplate).where(PipelineCustomizedTemplate.id == template_id)
        )
        assert remaining is None

    def test_delete_template_raises_when_not_found(self, db_session_with_containers: Session) -> None:
        """Deleting a missing template raises the domain not-found error."""
        tenant_id = str(uuid4())

        repository = WorkspaceTemplateRepository(sessionmaker(bind=db_session_with_containers.get_bind()))
        with pytest.raises(RagPipelineResourceNotFoundError, match="Customized pipeline template not found"):
            repository.delete(tenant_id, str(uuid4()))
