import asyncio
import inspect
import logging
import string
import sys
from collections.abc import Collection
from collections.abc import Set as AbstractSet
from typing import Literal, override
from unittest.mock import Mock, patch

import pytest

from core.rag.models.document import Document
from core.rag.splitter.fixed_text_splitter import (
    EnhanceRecursiveCharacterTextSplitter,
    FixedRecursiveCharacterTextSplitter,
)
from core.rag.splitter.text_splitter import (
    RecursiveCharacterTextSplitter,
    TextSplitter,
    Tokenizer,
    TokenTextSplitter,
    _load_huggingface_tokenizer_base,
    _split_text_with_regex,
    split_text_on_tokens,
)


@pytest.mark.parametrize(
    ("text", "separator", "keep_separator", "expected"),
    [
        pytest.param("a,,b", ",", True, ["a,", ",", "b"], id="keeps-delimiters"),
        pytest.param("a,,b", ",", False, ["a", "b"], id="drops-delimiters"),
        pytest.param("a\n\nb", "\n", True, ["a\n", "b"], id="drops-newline-only-splits"),
        pytest.param("abc", ",", True, ["abc"], id="separator-absent"),
        pytest.param("", ",", True, [], id="empty-text"),
        pytest.param("a\nb", "", True, ["a", "\n", "b"], id="empty-separator-splits-chars"),
        pytest.param("a\nb", "", False, ["a", "\n", "b"], id="empty-separator-keeps-newlines"),
    ],
)
def test_split_text_with_regex(text: str, separator: str, keep_separator: bool, expected: list[str]) -> None:
    assert _split_text_with_regex(text, separator, keep_separator) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("abcdefgh", ["abcd", "cdef", "efgh", "gh"], id="windows-with-overlap"),
        pytest.param("a", ["a"], id="shorter-than-window"),
    ],
)
def test_split_text_on_tokens(text: str, expected: list[str]) -> None:
    tokenizer = Tokenizer(
        chunk_overlap=2,
        tokens_per_chunk=4,
        decode=lambda token_ids: "".join(chr(token_id) for token_id in token_ids),
        encode=lambda text: [ord(char) for char in text],
    )
    assert split_text_on_tokens(text=text, tokenizer=tokenizer) == expected


def test_text_splitter_is_abstract() -> None:
    assert inspect.isabstract(TextSplitter)


class TestRecursiveCharacterTextSplitter:
    def test_rejects_overlap_larger_than_chunk_size(self) -> None:
        with pytest.raises(ValueError, match="larger chunk overlap"):
            RecursiveCharacterTextSplitter(chunk_size=10, chunk_overlap=20)

    @pytest.mark.parametrize("text", ["", "     ", "\n\n\n\n"])
    def test_blank_text_produces_no_chunks(self, text: str) -> None:
        splitter = RecursiveCharacterTextSplitter(chunk_size=10, chunk_overlap=2)
        assert splitter.split_text(text) == []

    @pytest.mark.parametrize("chunk_size", [8, 10])
    def test_keeps_text_within_chunk_size_intact(self, chunk_size: int) -> None:
        splitter = RecursiveCharacterTextSplitter(chunk_size=chunk_size, chunk_overlap=0)
        assert splitter.split_text("aaa\n\nbbb") == ["aaa\n\nbbb"]

    @pytest.mark.parametrize("keep_separator", [True, False])
    def test_splits_at_paragraph_separator(self, keep_separator: bool) -> None:
        splitter = RecursiveCharacterTextSplitter(chunk_size=8, chunk_overlap=0, keep_separator=keep_separator)
        assert splitter.split_text("alpha\n\nbeta") == ["alpha", "beta"]

    def test_splits_at_newline_by_default(self) -> None:
        splitter = RecursiveCharacterTextSplitter(chunk_size=6, chunk_overlap=0)
        assert splitter.split_text("aaaa\nbbbb") == ["aaaa", "bbbb"]

    def test_recurses_to_word_level(self) -> None:
        splitter = RecursiveCharacterTextSplitter(chunk_size=8, chunk_overlap=0)
        assert splitter.split_text("short text with several words inside") == [
            "short",
            "text",
            "with",
            "several",
            "words",
            "inside",
        ]

    def test_falls_back_to_characters_with_overlap(self) -> None:
        splitter = RecursiveCharacterTextSplitter(chunk_size=10, chunk_overlap=2)
        assert splitter.split_text("verylongwordthatcannotbesplit") == [
            "verylongwo",
            "wordthatca",
            "cannotbesp",
            "split",
        ]

    def test_single_character_chunks(self) -> None:
        splitter = RecursiveCharacterTextSplitter(chunk_size=1, chunk_overlap=0)
        assert splitter.split_text("ABC") == ["A", "B", "C"]

    def test_explicit_separators(self) -> None:
        splitter = RecursiveCharacterTextSplitter(chunk_size=4, chunk_overlap=0, separators=[" "])
        assert splitter.split_text("aaaa bbbb cccc dddd") == ["aaaa ", "bbbb ", "cccc ", "dddd"]

    def test_chunk_overlap_produces_shared_words(self) -> None:
        splitter = RecursiveCharacterTextSplitter(chunk_size=5, chunk_overlap=3, separators=[" "])
        assert splitter.split_text("a b c d e f") == ["a b", "b c", "c d", "d e f"]

    def test_oversized_chunk_without_separator_is_kept_whole(self) -> None:
        splitter = RecursiveCharacterTextSplitter(chunk_size=6, chunk_overlap=0, separators=[" "])
        assert splitter.split_text("toolongword short") == ["toolongword ", "short"]

    def test_custom_length_function(self) -> None:
        def count_words(texts: list[str]) -> list[int]:
            return [len(text.split()) for text in texts]

        splitter = RecursiveCharacterTextSplitter(chunk_size=3, chunk_overlap=1, length_function=count_words)
        assert splitter.split_text("a b c d e f g") == ["a b c", "c d e", "e f g"]

    def test_merge_splits_logs_warning_for_oversized_total(self, caplog: pytest.LogCaptureFixture) -> None:
        splitter = RecursiveCharacterTextSplitter(chunk_size=5, chunk_overlap=1)
        with caplog.at_level(logging.WARNING, logger="core.rag.splitter.text_splitter"):
            merged = splitter._merge_splits(["abcdefghij", "b"], "", [10, 1])
        assert merged == ["abcdefghij", "b"]
        assert [record.levelno for record in caplog.records] == [logging.WARNING]


class TestDocuments:
    def test_chunks_inherit_document_metadata(self) -> None:
        splitter = RecursiveCharacterTextSplitter(chunk_size=8, chunk_overlap=0)
        documents = [
            Document(page_content="alpha\n\nbeta", metadata={"source": "a"}),
            Document(page_content="gamma", metadata={"source": "b"}),
        ]
        for result in (splitter.split_documents(documents), splitter.transform_documents(documents)):
            assert [(doc.page_content, doc.metadata) for doc in result] == [
                ("alpha", {"source": "a"}),
                ("beta", {"source": "a"}),
                ("gamma", {"source": "b"}),
            ]

    def test_add_start_index_records_chunk_offsets(self) -> None:
        splitter = RecursiveCharacterTextSplitter(chunk_size=6, chunk_overlap=0, add_start_index=True)
        docs = splitter.create_documents(["alpha beta gamma"])
        assert [(doc.page_content, doc.metadata["start_index"]) for doc in docs] == [
            ("alpha", 0),
            ("beta", 6),
            ("gamma", 11),
        ]

    def test_metadata_is_deep_copied_between_chunks(self) -> None:
        splitter = RecursiveCharacterTextSplitter(chunk_size=6, chunk_overlap=0)
        docs = splitter.create_documents(["alpha beta gamma"], [{"tags": ["v"]}])
        docs[0].metadata["tags"].append("changed")
        assert [doc.metadata["tags"] for doc in docs] == [["v", "changed"], ["v"], ["v"]]

    def test_atransform_documents_raises_not_implemented(self) -> None:
        splitter = RecursiveCharacterTextSplitter(chunk_size=20, chunk_overlap=5)
        with pytest.raises(NotImplementedError):
            asyncio.run(splitter.atransform_documents([Document(page_content="x", metadata={})]))


class _FakePreTrainedTokenizerBase:
    """Fake tokenizer base implementing the production tokenizer Protocol."""

    def encode(self, text: str) -> list[int]:
        raise NotImplementedError


class _FakeTokenizer(_FakePreTrainedTokenizerBase):
    """Count every character as two tokens so token and character limits differ."""

    @override
    def encode(self, text: str) -> list[int]:
        return [ord(char) for char in text for _ in range(2)]


class TestFromHuggingFaceTokenizer:
    def test_measures_chunks_in_tokens(self) -> None:
        splitter = RecursiveCharacterTextSplitter.from_huggingface_tokenizer(
            tokenizer=_FakeTokenizer(),
            tokenizer_base_provider=lambda: _FakePreTrainedTokenizerBase,
            chunk_size=4,
            chunk_overlap=0,
        )
        assert splitter.split_text("abcdef") == ["ab", "cd", "ef"]

    def test_rejects_non_tokenizer(self) -> None:
        with pytest.raises(ValueError, match="Tokenizer received was not an instance of PreTrainedTokenizerBase"):
            RecursiveCharacterTextSplitter.from_huggingface_tokenizer(
                tokenizer=object(),
                tokenizer_base_provider=lambda: _FakePreTrainedTokenizerBase,
            )

    def test_reports_missing_transformers(self) -> None:
        def _raising_tokenizer_base_provider() -> type[_FakePreTrainedTokenizerBase]:
            raise ImportError("transformers is not installed")

        with pytest.raises(ValueError, match="Could not import transformers"):
            RecursiveCharacterTextSplitter.from_huggingface_tokenizer(
                tokenizer=object(),
                tokenizer_base_provider=_raising_tokenizer_base_provider,
            )

    def test_default_provider_loads_transformers_base(self) -> None:
        assert isinstance(_load_huggingface_tokenizer_base(), type)


class _FakeEncoding:
    def encode(
        self,
        text: str,
        *,
        allowed_special: Literal["all"] | AbstractSet[str] = frozenset(),
        disallowed_special: Literal["all"] | Collection[str] = "all",
    ) -> list[int]:
        return [ord(char) for char in text]

    def decode(self, token_ids: list[int]) -> str:
        return "".join(chr(token_id) for token_id in token_ids)


class _FakeTiktoken:
    """Stand in for the lazily imported tiktoken module."""

    def __init__(self) -> None:
        self.named_encoding = _FakeEncoding()
        self.model_encoding = _FakeEncoding()

    def get_encoding(self, encoding_name: str) -> _FakeEncoding:
        assert encoding_name == "gpt2"
        return self.named_encoding

    def encoding_for_model(self, model_name: str) -> _FakeEncoding:
        assert model_name == "gpt-4"
        return self.model_encoding


class TestTokenTextSplitter:
    def test_splits_with_default_encoding(self) -> None:
        fake_tiktoken = _FakeTiktoken()
        with patch.dict(sys.modules, {"tiktoken": fake_tiktoken}):
            splitter = TokenTextSplitter(chunk_size=4, chunk_overlap=1)
        assert splitter._tokenizer is fake_tiktoken.named_encoding
        assert splitter.split_text("abcdefgh") == ["abcd", "defg", "gh"]

    def test_model_name_selects_model_encoding(self) -> None:
        fake_tiktoken = _FakeTiktoken()
        with patch.dict(sys.modules, {"tiktoken": fake_tiktoken}):
            splitter = TokenTextSplitter(model_name="gpt-4", chunk_size=5, chunk_overlap=1)
        assert splitter._tokenizer is fake_tiktoken.model_encoding

    def test_reports_missing_tiktoken(self) -> None:
        with patch.dict(sys.modules, {"tiktoken": None}):
            with pytest.raises(ImportError, match="Could not import tiktoken"):
                TokenTextSplitter(chunk_size=100, chunk_overlap=0)


class TestEnhanceRecursiveCharacterTextSplitter:
    @pytest.mark.parametrize("use_model", [False, True])
    def test_from_encoder_uses_character_lengths(self, use_model: bool) -> None:
        """Chunk limits count Unicode characters without invoking tokenization."""
        mock_model = Mock()
        splitter = EnhanceRecursiveCharacterTextSplitter.from_encoder(
            embedding_model_instance=mock_model if use_model else None,
            chunk_size=4,
            chunk_overlap=0,
            separators=[""],
        )

        assert splitter.split_text("aé中🙂b") == ["aé中🙂", "b"]
        assert splitter.split_text("") == []
        mock_model.get_text_embedding_num_tokens.assert_not_called()

    def test_character_fallback_preserves_single_newlines(self) -> None:
        text = "\n".join(f"SKU{i:04d}" for i in range(20))
        splitter = EnhanceRecursiveCharacterTextSplitter.from_encoder(
            embedding_model_instance=None,
            separators=["\n\n", "。", ". ", " ", ""],
            chunk_size=50,
            chunk_overlap=0,
        )

        chunks = splitter.split_text(text)

        assert chunks[0] == "SKU0000\nSKU0001\nSKU0002\nSKU0003\nSKU0004\nSKU0005\nSK"


class TestFixedRecursiveCharacterTextSplitter:
    def test_non_ascii_fixed_separator(self) -> None:
        splitter = FixedRecursiveCharacterTextSplitter(fixed_separator="。", chunk_size=50, chunk_overlap=5)
        assert splitter.split_text("这是第一句。这是第二句。这是第三句。") == [
            "这是第一句",
            "这是第二句",
            "这是第三句",
            "",
        ]

    def test_escaped_fixed_separator(self) -> None:
        data = "chunk 1\n\nsubchunk 1.\nsubchunk 2.\n\n---\n\nchunk 2\n\nsubchunk 1\nsubchunk 2."
        splitter = FixedRecursiveCharacterTextSplitter(fixed_separator="\\n\\n---\\n\\n")
        assert splitter.split_text(data) == [
            "chunk 1\n\nsubchunk 1.\nsubchunk 2.",
            "chunk 2\n\nsubchunk 1\nsubchunk 2.",
        ]

    def test_only_oversized_parts_are_split_recursively(self) -> None:
        splitter = FixedRecursiveCharacterTextSplitter(chunk_size=12, chunk_overlap=0)
        assert splitter.split_text("one\n\naaaa bbbb cccc dddd\n\ntwo") == ["one", "aaaa bbbb", "cccc dddd", "two"]

    def test_default_separators_split_at_chinese_full_stop(self) -> None:
        splitter = FixedRecursiveCharacterTextSplitter(fixed_separator="", chunk_size=8, chunk_overlap=0)
        assert splitter.split_text("第一句话。第二句话。第三句话。") == ["第一句话。", "第二句话。", "第三句话。"]

    def test_collapses_repeated_spaces_when_splitting_words(self) -> None:
        splitter = FixedRecursiveCharacterTextSplitter(
            fixed_separator="", separators=[" ", ""], chunk_size=12, chunk_overlap=0
        )
        assert splitter.split_text("word1  word2   word3    word4") == ["word1 word2", "word3 word4"]

    def test_preserves_spaces_when_recursively_splitting_long_paragraph(self) -> None:
        text = "여름철에는 항상 기상상황에 주목하며 주변 사람들과 함께 정보를 공유합니다."
        splitter = FixedRecursiveCharacterTextSplitter(
            fixed_separator="\n\n",
            chunk_size=20,
            chunk_overlap=0,
            keep_separator=True,
        )

        result = splitter.split_text(text)

        assert len(result) > 1
        assert " ".join(result) == text

    def test_character_level_splitting_applies_overlap(self) -> None:
        splitter = FixedRecursiveCharacterTextSplitter(
            fixed_separator="", separators=[""], chunk_size=10, chunk_overlap=3
        )
        assert splitter.split_text(string.ascii_uppercase) == ["ABCDEFGHIJ", "HIJKLMNOPQ", "OPQRSTUVWX", "VWXYZ"]

    @pytest.mark.parametrize("chunk_overlap", [0, 5, 25, 30], ids=["zero", "ordinary", "half", "greater-than-half"])
    def test_character_level_splitting_preserves_requested_overlap(self, chunk_overlap: int) -> None:
        """Keep the configured overlap consistent across every character chunk."""
        text = "".join(chr(0x4E00 + i) for i in range(180))
        chunk_size = 50
        splitter = FixedRecursiveCharacterTextSplitter(
            fixed_separator="", separators=[""], chunk_size=chunk_size, chunk_overlap=chunk_overlap
        )

        chunks = splitter.split_text(text)

        assert len(chunks) >= 4
        assert all(len(chunk) <= chunk_size for chunk in chunks)
        starts = [text.index(chunk) for chunk in chunks]
        assert starts[0] == 0
        for previous, current, previous_start, current_start in zip(
            chunks, chunks[1:], starts, starts[1:], strict=False
        ):
            assert text[previous_start : previous_start + len(previous)] == previous
            assert text[current_start : current_start + len(current)] == current
            assert current_start == previous_start + len(previous) - chunk_overlap
            if chunk_overlap:
                assert previous[-chunk_overlap:] == current[:chunk_overlap]
        assert starts[-1] + len(chunks[-1]) == len(text)

    def test_character_level_splitting_uses_custom_lengths_for_overlap(self) -> None:
        """Use the configured length function when retaining overlap characters."""
        text = "".join(chr(0x4E00 + i) for i in range(180))

        def doubled_character_length(texts: list[str]) -> list[int]:
            return [2 * len(value) for value in texts]

        splitter = FixedRecursiveCharacterTextSplitter(
            fixed_separator="",
            separators=[""],
            chunk_size=100,
            chunk_overlap=60,
            length_function=doubled_character_length,
        )

        chunks = splitter.split_text(text)

        assert all(doubled_character_length([chunk])[0] <= splitter._chunk_size for chunk in chunks)
        starts = [text.index(chunk) for chunk in chunks]
        assert all(
            current_start == previous_start + len(previous) - 30
            for previous, current_start, previous_start in zip(chunks, starts[1:], starts, strict=False)
        )

    def test_character_level_splitting_keeps_variable_length_chunks_within_limit(self) -> None:
        """Trim overlap further when the next character has a larger custom length."""
        text = "abcdefghij"
        character_lengths: dict[str, int] = dict.fromkeys(text, 2)
        character_lengths["f"] = 5

        def variable_character_length(texts: list[str]) -> list[int]:
            return [sum(character_lengths[character] for character in value) for value in texts]

        splitter = FixedRecursiveCharacterTextSplitter(
            fixed_separator="",
            separators=[""],
            chunk_size=10,
            chunk_overlap=8,
            length_function=variable_character_length,
        )

        chunks = splitter.split_text(text)

        assert all(variable_character_length([chunk])[0] <= 10 for chunk in chunks)
        starts = [text.index(chunk) for chunk in chunks]
        assert starts[0] == 0
        for previous, current, previous_start, current_start in zip(
            chunks, chunks[1:], starts, starts[1:], strict=False
        ):
            assert text[previous_start : previous_start + len(previous)] == previous
            assert text[current_start : current_start + len(current)] == current
            assert current_start <= previous_start + len(previous)
        assert starts[-1] + len(chunks[-1]) == len(text)

    def test_character_fallback_preserves_single_newlines(self) -> None:
        text = "\n".join(f"SKU{i:04d}" for i in range(20))
        splitter = FixedRecursiveCharacterTextSplitter(
            separators=["\n\n", "。", ". ", " ", ""],
            chunk_size=50,
            chunk_overlap=0,
        )

        chunks = splitter.split_text(text)

        assert chunks[0] == "SKU0000\nSKU0001\nSKU0002\nSKU0003\nSKU0004\nSKU0005\nSK"

    def test_oversized_split_falls_back_to_next_separators(self) -> None:
        splitter = FixedRecursiveCharacterTextSplitter(
            fixed_separator="", separators=[".", " ", ""], chunk_size=10, chunk_overlap=2
        )
        assert splitter.recursive_split_text("short." + "x" * 24) == ["short.", "x" * 10, "x" * 10, "x" * 8]

    def test_newline_separator_preserves_blank_lines(self) -> None:
        splitter = FixedRecursiveCharacterTextSplitter(
            fixed_separator="", separators=["\n", ""], chunk_size=50, chunk_overlap=5
        )
        assert splitter.recursive_split_text("line1\n\nline2\n\nline3") == ["line1\n\nline2\n\nline3"]

    def test_oversized_split_without_further_separators_is_kept_whole(self) -> None:
        splitter = FixedRecursiveCharacterTextSplitter(
            fixed_separator="", separators=["\n"], chunk_size=10, chunk_overlap=2
        )
        assert splitter.recursive_split_text("aa\n" + "b" * 15 + "\ncc") == ["aa", "b" * 15 + "\n", "cc"]
