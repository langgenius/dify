from sqlalchemy.orm import Session, sessionmaker

from models.dataset import PipelineBuiltInTemplate
from repositories.knowledge.rag_pipeline.pipeline_template_repository import BuiltInTemplateRepository

TEMPLATE_ID = "11111111-1111-1111-1111-111111111111"


def _template(
    *,
    template_id: str = TEMPLATE_ID,
    language: str = "en-US",
    name: str = "Template 1",
) -> PipelineBuiltInTemplate:
    template = PipelineBuiltInTemplate(
        name=name,
        description="desc",
        icon={"background": "#fff"},
        copyright="copyright",
        privacy_policy="https://example.com/privacy",
        position=1,
        chunk_structure="general",
        yaml_content="workflow:\n  graph:\n    nodes: []",
        install_count=0,
        language=language,
    )
    template.id = template_id
    return template


def test_get_pipeline_templates(sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]) -> None:
    target = _template()
    wrong_language = _template(
        template_id="22222222-2222-2222-2222-222222222222",
        language="zh-Hans",
        name="Wrong Language",
    )
    sqlite_session.add_all([target, wrong_language])
    sqlite_session.commit()
    retrieval = BuiltInTemplateRepository(sqlite_session_factory)

    result = retrieval.get_pipeline_templates("en-US", "workspace")

    assert result == {
        "pipeline_templates": [
            {
                "id": TEMPLATE_ID,
                "name": "Template 1",
                "description": "desc",
                "icon": {"background": "#fff"},
                "copyright": "copyright",
                "privacy_policy": "https://example.com/privacy",
                "position": 1,
                "chunk_structure": "general",
            }
        ]
    }


def test_get_pipeline_template_detail_returns_detail(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
) -> None:
    sqlite_session.add(_template())
    sqlite_session.commit()
    retrieval = BuiltInTemplateRepository(sqlite_session_factory)

    detail = retrieval.get_pipeline_template_detail(TEMPLATE_ID, "tenant-1")

    assert detail == {
        "id": TEMPLATE_ID,
        "name": "Template 1",
        "icon_info": {"background": "#fff"},
        "description": "desc",
        "chunk_structure": "general",
        "export_data": "workflow:\n  graph:\n    nodes: []",
        "graph": {"nodes": []},
    }


def test_get_pipeline_template_detail_returns_none_when_not_found(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    retrieval = BuiltInTemplateRepository(sqlite_session_factory)

    result = retrieval.get_pipeline_template_detail(TEMPLATE_ID, "tenant-1")

    assert result is None
