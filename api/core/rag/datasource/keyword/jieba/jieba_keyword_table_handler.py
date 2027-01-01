import copy
import re
import unicodedata
from collections.abc import Callable, Iterator
from itertools import groupby
from operator import itemgetter
from typing import cast

from jieba import Tokenizer


def _is_han_character(char: str) -> bool:
    code = ord(char)
    return 0x3400 <= code <= 0x4DBF or 0x4E00 <= code <= 0x9FFF or 0xF900 <= code <= 0xFAFF


def _is_unicode_word_character(char: str) -> bool:
    return char == "_" or unicodedata.category(char)[0] in {"L", "N", "M"}


def _has_non_han_character(text: str) -> bool:
    return any(
        not char.isascii() and not _is_han_character(char) and unicodedata.category(char)[0] in {"L", "N", "M"}
        for char in text
    )


def _has_non_han_word(text: str) -> bool:
    return _has_non_han_character(unicodedata.normalize("NFC", text))


def _iter_script_runs(word: str) -> Iterator[tuple[bool, str]]:
    run: list[str] = []
    is_han: bool | None = None
    for char in word:
        current = _is_han_character(char)
        if is_han is None or current == is_han:
            run.append(char)
            is_han = current
        else:
            yield is_han, "".join(run)
            run = [char]
            is_han = current
    if run and is_han is not None:
        yield is_han, "".join(run)


class _UnicodeAwareTokenizer:
    """Keep non-Han Unicode words intact while letting jieba segment other spans."""

    def __init__(self, base: Tokenizer) -> None:
        self._base = base

    def cut(self, sentence: str) -> Iterator[str]:
        normalized = unicodedata.normalize("NFC", sentence)
        pending: list[str] = []
        for is_word, group in groupby(normalized, key=_is_unicode_word_character):
            chunk = "".join(group)
            if not is_word:
                pending.append(chunk)
                continue
            for _, part in _iter_script_runs(chunk):
                if not _has_non_han_character(part):
                    pending.append(part)
                    continue
                if pending:
                    yield from self._base.cut("".join(pending))
                    pending.clear()
                yield part
        if pending:
            yield from self._base.cut("".join(pending))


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
                self.tokenizer: Tokenizer | None = None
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
                    tokens = re.findall(r"\w+", sentence)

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
        """Extract keywords with JIEBA tfidf."""
        tfidf = self._tfidf
        base_tokenizer = tfidf.tokenizer
        if _has_non_han_word(text) and isinstance(base_tokenizer, Tokenizer):
            tfidf = copy.copy(tfidf)
            tfidf.tokenizer = _UnicodeAwareTokenizer(base_tokenizer)  # pyrefly: ignore[bad-assignment]
        keywords = tfidf.extract_tags(
            sentence=text,
            topK=max_keywords_per_chunk or 10,
        )
        # jieba.analyse.extract_tags returns an untyped list when withFlag is False by default.
        keywords = cast(list[str], keywords)

        return set(self._expand_tokens_with_subtokens(set(keywords)))

    def _expand_tokens_with_subtokens(self, tokens: set[str]) -> set[str]:
        """Get subtokens from a list of tokens., filtering for stopwords."""
        from core.rag.datasource.keyword.jieba.stopwords import STOPWORDS

        results = set()
        for token in tokens:
            results.add(token)
            sub_tokens = re.findall(r"\w+", token)
            if len(sub_tokens) > 1:
                results.update({w for w in sub_tokens if w not in STOPWORDS})

        return results
