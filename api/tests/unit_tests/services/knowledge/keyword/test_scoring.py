import math

import pytest

from services.knowledge.entities.document import Document
from services.knowledge.keyword.extraction import JiebaKeywordTableHandler, keyword_scores


def test_keyword_scores_keep_document_order_and_weight_rare_terms(monkeypatch: pytest.MonkeyPatch) -> None:
    def extract(_self: JiebaKeywordTableHandler, text: str, _limit: int | None) -> set[str]:
        return set(text.split())

    monkeypatch.setattr(JiebaKeywordTableHandler, "extract_keywords", extract)
    documents = [Document(page_content=text) for text in ("common", "rare common", "")]
    scores = keyword_scores("rare", documents)

    rare, common = 1 + math.log(4 / 2), 1 + math.log(4 / 3)
    assert scores == pytest.approx([0.0, rare / math.hypot(rare, common), 0.0])
    assert documents[1].metadata["keywords"] == {"rare", "common"}
