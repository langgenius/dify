import pytest
from sqlalchemy.orm import Session


def test_dataset_rows_filters_malformed_ids(monkeypatch: pytest.MonkeyPatch, sqlite_session: Session) -> None:
    """Mention ids are user-editable text: a non-UUID id must read as missing
    (placeholder semantics), never reach the UUID-typed dataset query (E2E 500)."""
    captured: dict[str, list[str]] = {}

    def fake_get_datasets_by_ids(
        _session: Session, *, tenant_id: str, dataset_ids: list[str], **_kwargs: object
    ) -> tuple[list[object], int]:
        assert tenant_id == "tenant-1"
        captured["ids"] = dataset_ids
        return [], 0

    import services.agent.knowledge_datasets as knowledge_datasets_module
    from services.agent.knowledge_datasets import get_tenant_knowledge_dataset_rows

    monkeypatch.setattr(knowledge_datasets_module, "list_datasets_by_ids", fake_get_datasets_by_ids)

    valid = "550e8400-e29b-41d4-a716-446655440000"
    rows = get_tenant_knowledge_dataset_rows(
        session=sqlite_session, tenant_id="tenant-1", dataset_ids=["9999dead-beef", valid]
    )
    assert rows == {}
    assert captured["ids"] == [valid]

    # all-malformed input never touches the DB
    captured.clear()
    assert get_tenant_knowledge_dataset_rows(session=sqlite_session, tenant_id="tenant-1", dataset_ids=["nope"]) == {}
    assert captured == {}
