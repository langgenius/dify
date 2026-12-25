import pytest
from sqlalchemy.orm import Session, sessionmaker

from models.account import Account
from models.dataset import PipelineCustomizedTemplate
from repositories.knowledge.rag_pipeline.pipeline_template_repository import WorkspaceTemplateRepository
from services.entities.knowledge_entities.rag_pipeline_entities import IconInfo
from services.errors.file import UploadFileReferenceNotFoundError
from services.errors.rag_pipeline import PipelineTemplateNameConflictError
from tests.helpers.unit.model_factories import make_tenant

TENANT_ID = "11111111-1111-1111-1111-111111111111"
OTHER_TENANT_ID = "22222222-2222-2222-2222-222222222222"
CREATOR_ID = "33333333-3333-3333-3333-333333333333"
TEMPLATE_ID = "44444444-4444-4444-4444-444444444444"


def _template(
    *,
    template_id: str = TEMPLATE_ID,
    tenant_id: str = TENANT_ID,
    language: str = "en-US",
    name: str = "Custom Template",
) -> PipelineCustomizedTemplate:
    template = PipelineCustomizedTemplate(
        tenant_id=tenant_id,
        name=name,
        description="desc",
        icon={"background": "#fff"},
        position=2,
        chunk_structure="parent-child",
        yaml_content="workflow:\n  graph:\n    edges: []",
        install_count=0,
        language=language,
        created_by=CREATOR_ID,
    )
    template.id = template_id
    return template


def test_get_pipeline_templates(sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]) -> None:
    target = _template()
    wrong_language = _template(
        template_id="55555555-5555-5555-5555-555555555555",
        language="zh-Hans",
        name="Wrong Language",
    )
    other_tenant = _template(
        template_id="66666666-6666-6666-6666-666666666666",
        tenant_id=OTHER_TENANT_ID,
        name="Other Tenant",
    )
    sqlite_session.add_all([target, wrong_language, other_tenant])
    sqlite_session.commit()
    retrieval = WorkspaceTemplateRepository(sqlite_session_factory)

    result = retrieval.get_pipeline_templates("en-US", TENANT_ID)

    assert result == {
        "pipeline_templates": [
            {
                "id": TEMPLATE_ID,
                "name": "Custom Template",
                "description": "desc",
                "icon": {"background": "#fff"},
                "position": 2,
                "chunk_structure": "parent-child",
            }
        ]
    }


def test_get_pipeline_template_detail_returns_detail(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
) -> None:
    creator = Account(name="creator", email="creator@example.com")
    creator.id = CREATOR_ID
    sqlite_session.add_all([creator, _template()])
    sqlite_session.commit()
    retrieval = WorkspaceTemplateRepository(sqlite_session_factory)

    detail = retrieval.get_pipeline_template_detail(TEMPLATE_ID, TENANT_ID)

    assert detail == {
        "id": TEMPLATE_ID,
        "name": "Custom Template",
        "icon_info": {"background": "#fff"},
        "description": "desc",
        "chunk_structure": "parent-child",
        "yaml_content": "workflow:\n  graph:\n    edges: []",
        "created_by": "creator",
    }


def test_get_pipeline_template_detail_rejects_other_tenant(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
) -> None:
    sqlite_session.add(_template(tenant_id=OTHER_TENANT_ID))
    sqlite_session.commit()
    retrieval = WorkspaceTemplateRepository(sqlite_session_factory)

    result = retrieval.get_pipeline_template_detail(TEMPLATE_ID, TENANT_ID)

    assert result is None


def test_deleted_creator_keeps_template_accessible(sqlite_session_factory: sessionmaker[Session]) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(_template())

    detail = WorkspaceTemplateRepository(sqlite_session_factory).get_pipeline_template_detail(TEMPLATE_ID, TENANT_ID)
    assert detail is not None
    assert detail["created_by"] == ""


def test_failed_update_preserves_template_metadata(sqlite_session_factory: sessionmaker[Session]) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                make_tenant(tenant_id=TENANT_ID),
                _template(),
                _template(template_id="55555555-5555-5555-5555-555555555555", name="Taken"),
            ]
        )
    repository = WorkspaceTemplateRepository(sqlite_session_factory)

    with pytest.raises(PipelineTemplateNameConflictError):
        repository.update(
            TENANT_ID, TEMPLATE_ID, actor_id=CREATOR_ID, name="Taken", description="", icon=IconInfo(icon="")
        )
    with pytest.raises(UploadFileReferenceNotFoundError):
        repository.update(
            TENANT_ID,
            TEMPLATE_ID,
            actor_id=CREATOR_ID,
            name="Renamed",
            description="Changed",
            icon=IconInfo(icon="77777777-7777-7777-7777-777777777777", icon_type="image"),
        )

    with sqlite_session_factory() as session:
        template = session.get_one(PipelineCustomizedTemplate, TEMPLATE_ID)
        assert (template.name, template.description, template.icon, template.updated_by) == (
            "Custom Template",
            "desc",
            {"background": "#fff"},
            None,
        )
