import itertools
import re
import unicodedata
from collections.abc import Callable
from operator import itemgetter
from typing import cast

# jieba keeps only Han characters and ASCII letters/digits together and emits every other
# character as its own token, which TF-IDF then drops for being one character long. Words
# of space-delimited alphabets in these ranges (Latin with diacritics, Greek, Cyrillic,
# Armenian, Hebrew, Arabic, Indic scripts, Georgian, Vietnamese, Arabic presentation forms)
# are therefore kept whole before extraction. Scripts written without spaces are left to jieba.
_SPACE_DELIMITED_SCRIPT_RANGES = (
    (0x00C0, 0x0DFF),
    (0x10A0, 0x10FF),
    (0x1E00, 0x1FFF),
    (0xFB00, 0xFDFF),
    (0xFE70, 0xFEFF),
)
_PLACEHOLDER_PREFIX = "dfykw"


def _is_word_char(char: str) -> bool:
    """Treat combining marks (accents, Arabic harakat, Indic vowel signs) as part of a word."""
    return char.isalnum() or char == "_" or unicodedata.category(char).startswith("M")


def _is_space_delimited_script_char(char: str) -> bool:
    code = ord(char)
    return _is_word_char(char) and any(start <= code <= end for start, end in _SPACE_DELIMITED_SCRIPT_RANGES)


def _split_words(text: str) -> list[str]:
    return ["".join(group) for is_word, group in itertools.groupby(text, key=_is_word_char) if is_word]


def _placeholder(prefix: str, index: int) -> str:
    """Return an ASCII-letters-only token, which jieba keeps whole."""
    suffix = ""
    while True:
        index, remainder = divmod(index, 26)
        suffix = chr(ord("a") + remainder) + suffix
        if index == 0:
            return prefix + suffix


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
        protected_text, words_by_placeholder = self._protect_space_delimited_words(text)
        keywords = self._tfidf.extract_tags(
            sentence=protected_text,
            topK=max_keywords_per_chunk or 10,
        )
        # jieba.analyse.extract_tags returns an untyped list when withFlag is False by default.
        keywords = cast(list[str], keywords)
        keywords = [words_by_placeholder.get(keyword, keyword) for keyword in keywords]

        return set(self._expand_tokens_with_subtokens(set(keywords)))

    @staticmethod
    def _protect_space_delimited_words(text: str) -> tuple[str, dict[str, str]]:
        """Replace each word of a space-delimited non-ASCII alphabet with an ASCII placeholder.

        jieba would split such a word into single characters ("café" -> "caf", "é"; Arabic or
        Cyrillic words entirely), so TF-IDF never saw it. A placeholder stays one token, takes part
        in TF-IDF ranking like any other word, and is mapped back afterwards. One-character words
        and stopwords are dropped, as TF-IDF drops them. Text without such words is unchanged.
        """
        from core.rag.datasource.keyword.jieba.stopwords import STOPWORDS

        if text.isascii():
            return text, {}

        prefix = _PLACEHOLDER_PREFIX
        while prefix in text.lower():
            prefix += "x"

        pieces: list[str] = []
        placeholders_by_word: dict[str, str] = {}
        for is_word, group in itertools.groupby(text, key=_is_word_char):
            run = "".join(group)
            # Runs that mix in Han, kana, Hangul or another script are left to jieba.
            if (
                not is_word
                or run.isascii()
                or not all(char.isascii() or _is_space_delimited_script_char(char) for char in run)
            ):
                pieces.append(run)
                continue
            word = unicodedata.normalize("NFC", run)
            if len(word) < 2 or word.lower() in STOPWORDS:
                pieces.append(" ")
                continue
            placeholder = placeholders_by_word.setdefault(word, _placeholder(prefix, len(placeholders_by_word)))
            pieces.append(f" {placeholder} ")

        return "".join(pieces), {placeholder: word for word, placeholder in placeholders_by_word.items()}

    def _expand_tokens_with_subtokens(self, tokens: set[str]) -> set[str]:
        """Get subtokens from a list of tokens., filtering for stopwords."""
        from core.rag.datasource.keyword.jieba.stopwords import STOPWORDS

        results = set()
        for token in tokens:
            results.add(token)
            sub_tokens = _split_words(token)
            if len(sub_tokens) > 1:
                results.update({w for w in sub_tokens if w not in STOPWORDS})

        return results
