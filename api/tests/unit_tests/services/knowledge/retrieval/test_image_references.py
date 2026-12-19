"""A retrieval grants a short-lived capability, not access to arbitrary uploads."""

import pytest
from sqlalchemy import Delete, Update, delete, select, update
from sqlalchemy.orm import Session

from extensions.ext_redis import RedisClientWrapper
from models.dataset import Document, DocumentSegment, SegmentAttachmentBinding
from models.model import App, AppMode, UploadFile
from services.knowledge.entities.inner_retrieval import InnerKnowledgeRetrieveCaller
from services.knowledge.entities.retrieval import Source, SourceMetadata
from services.knowledge.retrieval import image_references as images
from services.knowledge.segments.adapters import sign_segment_text
from tests.helpers.unit.knowledge_agent import FakeRedis
from tests.helpers.unit.knowledge_images import issue_test_image, seed_image_hits
from tests.helpers.unit.model_factories import make_upload_file

_CALLER = InnerKnowledgeRetrieveCaller(
    tenant_id="tenant-1",
    app_id="app-1",
    user_id="user-1",
    user_from="end-user",
    invoke_from="web-app",
    conversation_id="conversation-1",
    agent_run_id="run-1",
)


# spec: agent-v2-backend-composition/reject-an-unavailable-knowledge-image
def test_handle_requires_the_original_caller_and_live_cache(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = FakeRedis()
    ref = issue_test_image(sqlite_session, monkeypatch, caller=_CALLER, cache=cache)
    (key,) = cache.values
    assert 0 < cache.ttl(key) <= 300
    info = images.resolve_knowledge_image_info(caller=_CALLER, reference=ref)
    assert info
    assert info.page == "7"
    assert info.caption == "Diagram"
    assert info.file.storage_key == "uploads/diagram.png"
    assert info.file.filename == "diagram.png"
    for field in ("tenant_id", "app_id", "user_id", "user_from", "conversation_id", "agent_run_id"):
        other = _CALLER.model_copy(update={field: "account" if field == "user_from" else "other"})
        assert images.resolve_knowledge_image(caller=other, reference=ref) is None
    cache.lapse(key)
    assert images.resolve_knowledge_image(caller=_CALLER, reference=ref) is None


_ACCESS_REVOCATIONS = (
    update(App).values(mode=AppMode.CHAT),
    update(Document).values(archived=True),
    update(DocumentSegment).values(enabled=False),
    delete(SegmentAttachmentBinding),
    update(UploadFile).values(tenant_id="other"),
    update(UploadFile).values(mime_type="text/html"),
    update(UploadFile).values(size=images.MAX_VISION_BYTES + 1),
)


# spec: agent-v2-backend-composition/reject-an-unavailable-knowledge-image
@pytest.mark.parametrize("revoke", _ACCESS_REVOCATIONS)
def test_handle_rechecks_current_hit(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch, revoke: Update | Delete
) -> None:
    ref = issue_test_image(sqlite_session, monkeypatch, caller=_CALLER)
    assert images.resolve_knowledge_image(caller=_CALLER, reference=ref)
    sqlite_session.execute(revoke)
    sqlite_session.commit()
    assert images.resolve_knowledge_image(caller=_CALLER, reference=ref) is None


def test_issuance_is_bounded_and_preserves_sources_when_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    source = Source(
        metadata=SourceMetadata(
            dataset_id="dataset",
            dataset_name="Docs",
            document_id="doc",
            document_name="Book",
            data_source_type="upload_file",
            segment_id="segment",
        ),
        title="Book",
        content="Text",
        files=[
            {"id": str(i), "name": "fig.png", "size": i, "mime_type": "image/png", "extension": "png", "source_url": ""}
            for i in range(10)
        ],
    )
    cache = FakeRedis()
    monkeypatch.setattr(images, "redis_client", cache)
    for missing in ("agent_run_id", "conversation_id"):
        caller = _CALLER.model_copy(update={missing: None})
        assert images.issue_knowledge_image_references(caller, [source])[0].model_dump() == source.model_dump()
    assert not cache.values
    result = images.issue_knowledge_image_references(_CALLER, [source])[0]
    assert result.files
    assert "knowledge_ref" not in result.files[0]
    assert len(cache.values) == sum("knowledge_ref" in f for f in result.files) == 8
    assert source.files
    assert all("knowledge_ref" not in f for f in source.files)
    monkeypatch.setattr(images, "redis_client", RedisClientWrapper())
    assert images.issue_knowledge_image_references(_CALLER, [source])[0].model_dump() == source.model_dump()

    file_id = "ba6063f8-67cd-471c-bb81-6911f0447483"
    source.files[0]["id"] = file_id
    source.files[0]["mime_type"] = None
    unrelated = "![other](https://example.com/chart) /files/7df0aea2-528f-4072-b1c6-2757d1d41dba/image-preview"
    source.content = sign_segment_text(
        f"Text ![Figure 1](/files/{file_id}/image-preview) {unrelated}\n/files/{file_id}/file-preview",
        allowed_uploads={file_id},
        allowed_tools=set(),
    )
    source.summary = source.content
    projected = images.issue_knowledge_image_references(_CALLER, [source])[0]
    assert projected.content == f"Text Figure 1 {unrelated}\n"
    assert projected.summary == projected.content
    assert "sign=" in source.content


# spec: agent-v2-backend-composition/retrieve-images-with-distinct-hits
def test_image_captions_follow_bound_uploads_not_attachment_order(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep each image's own caption even when the database returns attachments in the opposite order."""
    front, back = [
        make_upload_file(name=f"{side}.png", extension="png", mime_type="image/png") for side in ("front", "back")
    ]
    seed_image_hits(sqlite_session, caller=_CALLER, uploads=[front], caption="Book")
    segment = sqlite_session.scalars(select(DocumentSegment)).one()
    unrelated = "![Logo](https://example.org/logo.png)"
    base = "https://kb.example.org:8443/dify/media"
    segment.content = (
        f"See ![Front]({base}/files/{front.id}/file-preview) and ![Back](/dify/files/{back.id}/image-preview). "
        f"{unrelated}"
    )
    sqlite_session.add_all(
        [
            back,
            SegmentAttachmentBinding(
                tenant_id=segment.tenant_id,
                dataset_id=segment.dataset_id,
                document_id=segment.document_id,
                segment_id=segment.id,
                attachment_id=back.id,
            ),
        ]
    )
    sqlite_session.commit()
    source = Source(
        metadata=SourceMetadata(
            dataset_id=segment.dataset_id,
            dataset_name="Docs",
            document_id=segment.document_id,
            document_name="Book",
            data_source_type="upload_file",
            segment_id=segment.id,
        ),
        title="Book",
        content=sign_segment_text(segment.content, allowed_uploads={front.id, back.id}, allowed_tools=set()),
        files=[
            {"id": f.id, "name": f.name, "size": f.size, "mime_type": f.mime_type, "extension": "png", "source_url": ""}
            for f in (back, front)
        ],
    )
    monkeypatch.setattr(images, "redis_client", FakeRedis())
    (result,) = images.issue_knowledge_image_references(_CALLER, [source])
    assert result.content == f"See Front and Back. {unrelated}"
    assert result.files
    assert [f["name"] for f in result.files] == ["Back", "Front"]
    for f in result.files:
        info = images.resolve_knowledge_image_info(caller=_CALLER, reference=f["knowledge_ref"])
        assert info
        assert info.file.related_id == f["id"]
        assert info.caption == f["name"]
        assert info.page is None
