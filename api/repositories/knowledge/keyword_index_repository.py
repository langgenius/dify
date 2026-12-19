"""Row-based inverted keyword index repository for economy knowledge bases."""

from collections.abc import Iterable, Mapping, Sequence

from sqlalchemy import CursorResult, delete, select
from sqlalchemy.orm import Session

from models.dataset import DatasetKeywordIndex

_MAX_KEYWORD_LENGTH = 255


def _normalize_keyword(keyword: str) -> str:
    return keyword.strip()[:_MAX_KEYWORD_LENGTH]


def has_keyword_index_rows(session: Session, *, dataset_id: str, current: bool = False) -> bool:
    """Return True if at least one normalized keyword index row exists for the dataset."""
    stmt = select(DatasetKeywordIndex.id).where(DatasetKeywordIndex.dataset_id == dataset_id).limit(1)
    if current:
        stmt = stmt.with_for_update(read=True)
    row = session.scalar(stmt)
    return row is not None


def node_exists_in_keyword_index(
    session: Session,
    *,
    dataset_id: str,
    node_id: str,
    current: bool = False,
) -> bool:
    """Return True if ``node_id`` has at least one indexed keyword row in ``dataset_id``."""
    stmt = (
        select(DatasetKeywordIndex.id)
        .where(
            DatasetKeywordIndex.dataset_id == dataset_id,
            DatasetKeywordIndex.node_id == node_id,
        )
        .limit(1)
    )
    if current:
        stmt = stmt.with_for_update(read=True)
    row = session.scalar(stmt)
    return row is not None


def insert_keyword_index_rows(
    session: Session,
    *,
    dataset_id: str,
    node_keywords: Mapping[str, Sequence[str] | set[str]],
) -> int:
    """Insert deduplicated ``(dataset_id, keyword, node_id)`` rows for the given nodes.

    Existing ``(keyword, node_id)`` pairs for the target ``node_ids`` are skipped so
    repeated writes for the same node remain idempotent across dialects.
    """
    if not node_keywords:
        return 0

    candidate_pairs: set[tuple[str, str]] = set()
    target_node_ids: set[str] = set()
    for node_id, keywords in node_keywords.items():
        if not node_id or not keywords:
            continue
        target_node_ids.add(node_id)
        for raw_keyword in keywords:
            normalized = _normalize_keyword(raw_keyword)
            if normalized:
                candidate_pairs.add((normalized, node_id))

    if not candidate_pairs:
        return 0

    existing_rows = session.execute(
        select(DatasetKeywordIndex.keyword, DatasetKeywordIndex.node_id).where(
            DatasetKeywordIndex.dataset_id == dataset_id,
            DatasetKeywordIndex.node_id.in_(target_node_ids),
        )
    ).all()
    existing_pairs = {(row[0], row[1]) for row in existing_rows}

    new_rows = [
        DatasetKeywordIndex(dataset_id=dataset_id, keyword=keyword, node_id=node_id)
        for keyword, node_id in sorted(candidate_pairs - existing_pairs)
    ]
    if not new_rows:
        return 0

    session.add_all(new_rows)
    session.flush()
    return len(new_rows)


def delete_keyword_index_by_node_ids(
    session: Session,
    *,
    dataset_id: str,
    node_ids: Sequence[str],
) -> int:
    """Delete all keyword index rows for ``node_ids`` within ``dataset_id``."""
    unique_node_ids = [node_id for node_id in dict.fromkeys(node_ids) if node_id]
    if not unique_node_ids:
        return 0

    result = session.execute(
        delete(DatasetKeywordIndex).where(
            DatasetKeywordIndex.dataset_id == dataset_id,
            DatasetKeywordIndex.node_id.in_(unique_node_ids),
        )
    )
    session.flush()
    return int(result.rowcount or 0) if isinstance(result, CursorResult) else 0


def delete_keyword_index_by_dataset(session: Session, *, dataset_id: str) -> int:
    """Delete all keyword index rows belonging to ``dataset_id``."""
    result = session.execute(delete(DatasetKeywordIndex).where(DatasetKeywordIndex.dataset_id == dataset_id))
    session.flush()
    return int(result.rowcount or 0) if isinstance(result, CursorResult) else 0


def search_keyword_index(
    session: Session,
    *,
    dataset_id: str,
    keywords: Iterable[str],
    candidate_ids: set[str] | None = None,
    current: bool = False,
) -> dict[str, set[str]]:
    """Query matching ``node_id`` sets only for the requested ``keywords``."""
    normalized_keywords = list(dict.fromkeys(k for raw in keywords if (k := _normalize_keyword(raw))))
    if not normalized_keywords:
        return {}
    if candidate_ids is not None and not candidate_ids:
        return {}

    stmt = select(DatasetKeywordIndex.keyword, DatasetKeywordIndex.node_id).where(
        DatasetKeywordIndex.dataset_id == dataset_id,
        DatasetKeywordIndex.keyword.in_(normalized_keywords),
    )
    if candidate_ids is not None:
        stmt = stmt.where(DatasetKeywordIndex.node_id.in_(candidate_ids))
    if current:
        stmt = stmt.with_for_update(read=True)

    postings: dict[str, set[str]] = {}
    for keyword, node_id in session.execute(stmt).all():
        postings.setdefault(keyword, set()).add(node_id)
    return postings


def backfill_keyword_index_from_legacy_table(
    session: Session,
    *,
    dataset_id: str,
    legacy_table: Mapping[str, Sequence[str] | set[str]],
) -> int:
    """Backfill normalized rows from a legacy ``{keyword: [node_id, ...]}`` mapping."""
    if not legacy_table:
        return 0

    node_keywords: dict[str, list[str]] = {}
    for keyword, node_ids in legacy_table.items():
        for node_id in node_ids:
            node_keywords.setdefault(node_id, []).append(keyword)

    return insert_keyword_index_rows(session, dataset_id=dataset_id, node_keywords=node_keywords)
