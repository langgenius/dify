import re
from collections.abc import Callable
from operator import itemgetter
from typing import cast

# Hyphen- or underscore-joined identifiers such as "st-771" or "model_function_description".
_COMPOUND_TERM_PATTERN = re.compile(r"[^\W_]+(?:[_-][^\W_]+)+")
# Single words with no hyphen or underscore.
_WORD_PATTERN = re.compile(r"[^\W_]+")


class JiebaKeywordTableHandler:
    def __init__(self):
        from core.rag.datasource.keyword.jieba.stopwords import STOPWORDS

        tfidf = self._load_tfidf_extractor()
        tfidf.stop_words = STOPWORDS  # type: ignore[attr-defined]
        self._tfidf = tfidf

    def _load_tfidf_extractor(self):
        """
        Load jieba TFIDF extractor with fallback strategy.

        Loading Flow:
        ┌─────────────────────────────────────────────────────────────────────┐
        │                      jieba.analyse.default_tfidf                    │
        │                              exists?                                │
        └─────────────────────────────────────────────────────────────────────┘
                           │                              │
                          YES                            NO
                           │                              │
                           ▼                              ▼
                ┌──────────────────┐       ┌──────────────────────────────────┐
                │  Return default  │       │   jieba.analyse.TFIDF exists?    │
                │      TFIDF       │       └──────────────────────────────────┘
                └──────────────────┘                │                │
                                                   YES              NO
                                                    │                │
                                                    │                ▼
                                                    │   ┌────────────────────────────┐
                                                    │   │  Try import from          │
                                                    │   │  jieba.analyse.tfidf.TFIDF │
                                                    │   └────────────────────────────┘
                                                    │          │            │
                                                    │        SUCCESS      FAILED
                                                    │          │            │
                                                    ▼          ▼            ▼
                                        ┌────────────────────────┐    ┌─────────────────┐
                                        │  Instantiate TFIDF()   │    │  Build fallback │
                                        │  & cache to default    │    │  _SimpleTFIDF   │
                                        └────────────────────────┘    └─────────────────┘
        """
        import jieba.analyse  # type: ignore

        tfidf = getattr(jieba.analyse, "default_tfidf", None)
        if tfidf is not None:
            return tfidf

        tfidf_class = getattr(jieba.analyse, "TFIDF", None)
        if tfidf_class is None:
            try:
                from jieba.analyse.tfidf import TFIDF  # type: ignore

                tfidf_class = TFIDF
            except Exception:
                tfidf_class = None

        if tfidf_class is not None:
            tfidf = tfidf_class()
            jieba.analyse.default_tfidf = tfidf  # type: ignore[attr-defined]
            return tfidf

        return self._build_fallback_tfidf()

    @staticmethod
    def _build_fallback_tfidf():
        """Fallback lightweight TFIDF for environments missing jieba's TFIDF."""
        import jieba  # type: ignore

        from core.rag.datasource.keyword.jieba.stopwords import STOPWORDS

        class _SimpleTFIDF:
            def __init__(self):
                self.stop_words = STOPWORDS
                self._lcut = getattr(jieba, "lcut", None)

            def extract_tags(self, sentence: str, top_k: int | None = 20, **kwargs):
                # Basic frequency-based keyword extraction as a fallback when TF-IDF is unavailable.
                top_k = cast(int | None, kwargs.pop("topK", top_k))
                if top_k is None:
                    top_k = 20
                cut = getattr(jieba, "cut", None)
                if self._lcut:
                    tokens = self._lcut(sentence)
                elif callable(cut):
                    tokens = list(cast(Callable[[str], list[str]], cut)(sentence))
                else:
                    tokens = re.findall(r"\w+(?:-\w+)*", sentence)

                words = [w for w in tokens if w and w not in self.stop_words]
                freq: dict[str, int] = {}
                for w in words:
                    freq[w] = freq.get(w, 0) + 1

                sorted_words = sorted(freq.items(), key=itemgetter(1), reverse=True)
                if top_k is not None:
                    sorted_words = sorted_words[:top_k]

                return [item[0] for item in sorted_words]

        return _SimpleTFIDF()

    def extract_keywords(self, text: str, max_keywords_per_chunk: int | None = 10) -> set[str]:
        """Extract keywords with JIEBA tfidf.

        Jieba's tokeniser splits compound identifiers like "st-771" (hyphen) or
        "model_function_description" (underscore) into separate tokens before
        TF-IDF scoring. Those sub-tokens are returned instead of the whole term,
        so the identifier is never indexed as a unit and cannot be recalled by an
        exact keyword match.

        To recover these compound terms we scan the raw text with a regex after
        TF-IDF and add every hyphen- or underscore-joined match directly to the
        keyword set, bypassing jieba's segmentation for those terms. The loose
        sub-tokens are then removed so they don't pollute the index, unless they
        also appear on their own elsewhere in the text.

        ``max_keywords_per_chunk`` is applied to the merged result rather than to
        each source separately: every compound identifier is kept, and the
        remaining slots go to the highest-scoring TF-IDF keywords. Truncating the
        compound terms instead would leave the identifiers past the cap unindexed,
        which is the very recall bug this method exists to fix.
        """
        keywords = self._tfidf.extract_tags(
            sentence=text,
            topK=max_keywords_per_chunk or 10,
        )
        # jieba.analyse.extract_tags returns an untyped list when withFlag is False by default.
        keywords = cast(list[str], keywords)

        # Collect compound identifiers that jieba's segmenter would otherwise split.
        # Covers both hyphenated terms (e.g. "st-771", "read-write") and
        # underscore-joined terms (e.g. "model_function_description"). Their presence
        # in the text is an explicit authorial choice and they must match as whole
        # units during retrieval, so none of them is dropped.
        compound_terms = list(dict.fromkeys(_COMPOUND_TERM_PATTERN.findall(text)))

        # Drop the loose subtokens jieba produced by splitting a compound term
        # (e.g. "st" and "771" from "st-771"), unless the subtoken also appears on
        # its own elsewhere in the text, in which case it is a real keyword.
        standalone_words = set(_WORD_PATTERN.findall(_COMPOUND_TERM_PATTERN.sub(" ", text)))
        subtoken_noise = {part for term in compound_terms for part in re.split(r"[_-]", term)}
        suppressed = subtoken_noise - standalone_words

        # Fill whatever the compound terms leave of the budget with TF-IDF keywords,
        # in the descending-score order jieba returned them.
        tfidf_keywords = [keyword for keyword in dict.fromkeys(keywords) if keyword not in suppressed]
        keyword_set = set(compound_terms)
        if max_keywords_per_chunk is not None:
            remaining_slots = max(max_keywords_per_chunk - len(keyword_set), 0)
            tfidf_keywords = tfidf_keywords[:remaining_slots]
        keyword_set.update(tfidf_keywords)

        return set(self._expand_tokens_with_subtokens(keyword_set))

    def _expand_tokens_with_subtokens(self, tokens: set[str]) -> set[str]:
        """Get subtokens from a list of tokens, filtering for stopwords.

        Hyphenated terms (e.g. "st-771", "type-a") are treated as atomic units and
        are NOT split, so manual keywords and technical identifiers survive both
        indexing and query expansion unchanged. Splitting only occurs for tokens that
        contain non-hyphen, non-word separators (e.g. spaces, slashes).
        """
        from core.rag.datasource.keyword.jieba.stopwords import STOPWORDS

        results = set()
        for token in tokens:
            results.add(token)
            # r"\w+(?:-\w+)*" keeps hyphenated compound tokens (e.g. "st-771") intact
            # while still splitting on other non-word characters.
            sub_tokens = re.findall(r"\w+(?:-\w+)*", token)
            if len(sub_tokens) > 1:
                results.update({w for w in sub_tokens if w not in STOPWORDS})

        return results
