"""Character splitting, overlap, and metadata preservation for knowledge indexing."""

import logging
import string

import pytest

from services.knowledge.entities.document import Document
from services.knowledge.indexing.splitting.fixed_text_splitter import (
    FixedRecursiveCharacterTextSplitter,
)
from services.knowledge.indexing.splitting.text_splitter import (
    RecursiveCharacterTextSplitter,
    TextSplitter,
    _split_text_with_regex,
)


@pytest.fixture
def sample_text():
    """Provide sample text for testing."""
    return """This is the first paragraph. It contains multiple sentences.

This is the second paragraph. It also has several sentences.

This is the third paragraph with more content."""


@pytest.fixture
def long_text():
    """Provide long text for testing chunking."""
    return " ".join([f"Sentence number {i}." for i in range(100)])


@pytest.fixture
def multilingual_text():
    """Provide multilingual text for testing."""
    return "This is English. 这是中文。日本語です。한국어입니다。"


@pytest.fixture
def markdown_text():
    """
    Provide markdown formatted text for testing.

    This fixture simulates a typical markdown document with headers,
    paragraphs, and code blocks.
    """
    return """# Main Title

This is an introduction paragraph with some content.

## Section 1

Content for section 1 with multiple sentences. This should be split appropriately.

### Subsection 1.1

More detailed content here.

## Section 2

Another section with different content.

```python
def example():
    return "code"
```

Final paragraph."""


class TestSplitTextWithRegex:
    """
    Test the _split_text_with_regex helper function.

    This helper function is used internally by text splitters to split
    text using regex patterns. It supports keeping or removing separators
    and handles special regex characters properly.
    """

    def test_split_with_separator_keep(self):
        """
        Test splitting text with separator kept.

        When keep_separator=True, the separator should be appended to each
        chunk (except possibly the last one). This is useful for maintaining
        document structure like paragraph breaks.
        """
        text = "Hello\nWorld\nTest"
        result = _split_text_with_regex(text, "\n", keep_separator=True)
        # Each line should keep its newline character
        assert result == ["Hello\n", "World\n", "Test"]

    def test_split_with_separator_no_keep(self):
        """Test splitting text without keeping separator."""
        text = "Hello\nWorld\nTest"
        result = _split_text_with_regex(text, "\n", keep_separator=False)
        assert result == ["Hello", "World", "Test"]

    def test_split_filters_empty_strings(self):
        """Test that empty strings and newlines are filtered out."""
        text = "Hello\n\nWorld"
        result = _split_text_with_regex(text, "\n", keep_separator=False)
        # Empty strings between consecutive separators should be filtered
        assert "" not in result
        assert result == ["Hello", "World"]


class TestRecursiveCharacterTextSplitter:
    """
    Test RecursiveCharacterTextSplitter functionality.

    RecursiveCharacterTextSplitter is the main text splitting class that
    recursively tries different separators (paragraph -> line -> word -> character)
    to split text into chunks of appropriate size. This is the most commonly
    used splitter for general text processing.
    """

    def test_initialization(self):
        """
        Test splitter initialization with default parameters.

        Verifies that the splitter is properly initialized with the correct
        chunk size, overlap, and default separator hierarchy.
        """
        splitter = RecursiveCharacterTextSplitter(chunk_size=100, chunk_overlap=10)
        assert splitter._chunk_size == 100
        assert splitter._chunk_overlap == 10
        # Default separators: paragraph, line, space, character
        assert splitter._separators == ["\n\n", "\n", " ", ""]

    def test_initialization_custom_separators(self):
        """Test splitter initialization with custom separators."""
        custom_separators = ["\n\n\n", "\n\n", "\n", " "]
        splitter = RecursiveCharacterTextSplitter(chunk_size=100, chunk_overlap=10, separators=custom_separators)
        assert splitter._separators == custom_separators

    def test_split_by_paragraph(self, sample_text):
        """Test splitting text by paragraphs."""
        splitter = RecursiveCharacterTextSplitter(chunk_size=100, chunk_overlap=10)
        result = splitter.split_text(sample_text)

        assert len(result) > 0
        assert all(isinstance(chunk, str) for chunk in result)
        # Verify chunks respect size limit (with some tolerance for overlap)
        assert all(len(chunk) <= 150 for chunk in result)

    def test_empty_separator_list_uses_default_line_boundaries(self) -> None:
        splitter = RecursiveCharacterTextSplitter(chunk_size=8, chunk_overlap=0, separators=[])
        assert splitter.split_text("alpha\nbeta\ngamma") == ["alpha", "beta", "gamma"]

    def test_split_by_space(self):
        """Test splitting by space when lines are too large."""
        text = "word1 word2 word3 word4 word5 word6 word7 word8"
        splitter = RecursiveCharacterTextSplitter(chunk_size=15, chunk_overlap=3)
        result = splitter.split_text(text)

        assert len(result) > 1
        assert all(isinstance(chunk, str) for chunk in result)

    def test_split_by_character(self):
        """Test splitting by character when words are too large."""
        text = "verylongwordthatcannotbesplit"
        splitter = RecursiveCharacterTextSplitter(chunk_size=10, chunk_overlap=2)
        result = splitter.split_text(text)

        assert len(result) > 1
        assert all(len(chunk) <= 12 for chunk in result)  # Allow for overlap

    @pytest.mark.parametrize(("keep_separator", "expected"), [(True, ["aa,bb,", "cc"]), (False, ["aa,bb", "cc"])])
    def test_keep_separator_at_chunk_boundary(self, keep_separator: bool, expected: list[str]) -> None:
        splitter = RecursiveCharacterTextSplitter(
            chunk_size=7, chunk_overlap=0, separators=[",", ""], keep_separator=keep_separator
        )
        assert splitter.split_text("aa,bb,cc") == expected

    @pytest.mark.parametrize(
        ("overlap", "expected"),
        [
            (0, ["abcd", "efgh", "i"]),
            (2, ["abcd", "cdef", "efgh", "ghi"]),
            (3, ["abcd", "bcde", "cdef", "defg", "efgh", "fghi"]),
        ],
    )
    def test_character_overlap_across_chunks(self, overlap: int, expected: list[str]) -> None:
        splitter = RecursiveCharacterTextSplitter(chunk_size=4, chunk_overlap=overlap, separators=[""])
        assert splitter.split_text("abcdefghi") == expected

    def test_empty_text(self):
        """Test splitting empty text."""
        splitter = RecursiveCharacterTextSplitter(chunk_size=100, chunk_overlap=10)
        result = splitter.split_text("")
        assert result == []

    def test_single_word(self):
        """Test splitting single word."""
        splitter = RecursiveCharacterTextSplitter(chunk_size=100, chunk_overlap=10)
        result = splitter.split_text("Hello")
        assert len(result) == 1
        assert result[0] == "Hello"

    def test_long_text_splitting(self, long_text):
        """Test splitting very long text."""
        splitter = RecursiveCharacterTextSplitter(chunk_size=100, chunk_overlap=20)
        result = splitter.split_text(long_text)

        assert len(result) > 5  # Should create multiple chunks
        assert all(isinstance(chunk, str) for chunk in result)
        # Verify all chunks are within reasonable size
        assert all(len(chunk) <= 150 for chunk in result)


class TestTextSplitterBasePaths:
    def test_merge_splits_logs_warning_for_oversized_total(self, caplog: pytest.LogCaptureFixture):
        splitter = RecursiveCharacterTextSplitter(chunk_size=5, chunk_overlap=1)
        with caplog.at_level(logging.WARNING, logger="services.knowledge.indexing.splitting.text_splitter"):
            merged = splitter._merge_splits(["abcdefghij", "b"], "", [10, 1])
        assert merged == ["abcdefghij", "b"]
        assert "Created a chunk of size 10, which is longer than the specified 5" in caplog.messages


class TestCharacterLengths:
    def test_unicode_character_length(self):
        splitter = RecursiveCharacterTextSplitter(chunk_size=4, chunk_overlap=0, separators=[""])
        assert splitter.split_text("aé中🙂b") == ["aé中🙂", "b"]
        assert splitter.split_text("") == []

    def test_character_fallback_preserves_single_newlines(self):
        text = "\n".join(f"SKU{i:04d}" for i in range(20))
        splitter = RecursiveCharacterTextSplitter(
            separators=["\n\n", "。", ". ", " ", ""],
            chunk_size=50,
            chunk_overlap=0,
        )

        chunks = splitter.split_text(text)

        assert chunks[0] == "SKU0000\nSKU0001\nSKU0002\nSKU0003\nSKU0004\nSKU0005\nSK"


class TestFixedRecursiveCharacterTextSplitter:
    """Test FixedRecursiveCharacterTextSplitter functionality."""

    def test_initialization_with_fixed_separator(self):
        """Test initialization with fixed separator."""
        splitter = FixedRecursiveCharacterTextSplitter(fixed_separator="\n\n", chunk_size=100, chunk_overlap=10)

        assert splitter._fixed_separator == "\n\n"
        assert splitter._chunk_size == 100
        assert splitter._chunk_overlap == 10

    def test_split_by_fixed_separator(self):
        """Test splitting by fixed separator first."""
        text = "Part 1\n\nPart 2\n\nPart 3"
        splitter = FixedRecursiveCharacterTextSplitter(fixed_separator="\n\n", chunk_size=100, chunk_overlap=10)

        result = splitter.split_text(text)

        assert len(result) >= 3
        assert all(isinstance(chunk, str) for chunk in result)

    def test_recursive_split_when_chunk_too_large(self):
        """Test recursive splitting when chunks exceed size limit."""
        # Create text with large chunks separated by fixed separator
        large_chunk = " ".join([f"word{i}" for i in range(50)])
        text = f"{large_chunk}\n\n{large_chunk}"

        splitter = FixedRecursiveCharacterTextSplitter(fixed_separator="\n\n", chunk_size=50, chunk_overlap=5)

        result = splitter.split_text(text)

        # Should split into more than 2 chunks due to size limit
        assert len(result) > 2

    def test_fixed_separator_precedes_recursive_splitting(self) -> None:
        splitter = FixedRecursiveCharacterTextSplitter(
            fixed_separator=";", separators=[":", ""], chunk_size=6, chunk_overlap=0
        )
        assert splitter.split_text("aa:bb:cc;dd") == ["aa:bb:", "cc", "dd"]

    def test_chinese_separator(self):
        """Test with Chinese period separator."""
        text = "这是第一句。这是第二句。这是第三句。"
        splitter = FixedRecursiveCharacterTextSplitter(fixed_separator="。", chunk_size=50, chunk_overlap=5)

        result = splitter.split_text(text)

        assert len(result) > 1, "Chinese period separator should split text into multiple chunks"
        assert all(isinstance(chunk, str) for chunk in result)
        assert result == ["这是第一句", "这是第二句", "这是第三句", ""]

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("aa  bb   cc", ["aa bb", "cc"]),
            ("aa\nbb\ncc", ["aa\nbb", "cc"]),
        ],
    )
    def test_recursive_whitespace_without_fixed_separator(self, text: str, expected: list[str]) -> None:
        splitter = FixedRecursiveCharacterTextSplitter(
            fixed_separator="", separators=[" ", "\n", ""], chunk_size=6, chunk_overlap=0
        )
        assert splitter.split_text(text) == expected

    def test_preserves_spaces_when_recursively_splitting_long_paragraph(self):
        """Ensure recursive space splitting preserves word boundaries."""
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

    def test_character_level_splitting(self):
        """Test character-level splitting when no separator works."""
        text = "verylongwordwithoutspaces"
        splitter = FixedRecursiveCharacterTextSplitter(
            fixed_separator="", separators=[""], chunk_size=10, chunk_overlap=2
        )

        result = splitter.split_text(text)

        assert len(result) > 1
        # Verify chunks respect size with overlap
        for chunk in result:
            assert len(chunk) <= 12  # chunk_size + some tolerance for overlap

    def test_character_fallback_preserves_single_newlines(self):
        text = "\n".join(f"SKU{i:04d}" for i in range(20))
        splitter = FixedRecursiveCharacterTextSplitter(
            separators=["\n\n", "。", ". ", " ", ""],
            chunk_size=50,
            chunk_overlap=0,
        )

        chunks = splitter.split_text(text)

        assert chunks[0] == "SKU0000\nSKU0001\nSKU0002\nSKU0003\nSKU0004\nSKU0005\nSK"

    def test_overlap_in_character_splitting(self) -> None:
        splitter = FixedRecursiveCharacterTextSplitter(
            fixed_separator="", separators=[""], chunk_size=4, chunk_overlap=2
        )
        assert splitter.split_text("abcdef") == ["abcd", "cdef"]

    def test_metadata_preservation_in_documents(self):
        """Test that metadata is preserved when splitting documents."""
        splitter = FixedRecursiveCharacterTextSplitter(fixed_separator="\n\n", chunk_size=50, chunk_overlap=5)

        docs = [
            Document(
                page_content="First part\n\nSecond part\n\nThird part",
                metadata={"source": "test.txt", "page": 1},
            )
        ]

        result = splitter.split_documents(docs)

        assert len(result) > 0
        # Verify all chunks have the original metadata
        for doc in result:
            assert doc.metadata.get("source") == "test.txt"
            assert doc.metadata.get("page") == 1

    def test_empty_text_handling(self):
        """Test handling of empty text."""
        splitter = FixedRecursiveCharacterTextSplitter(fixed_separator="\n\n", chunk_size=100, chunk_overlap=10)

        result = splitter.split_text("")

        # May return empty list or list with empty string depending on implementation
        assert isinstance(result, list)
        assert len(result) <= 1

    def test_single_chunk_text(self):
        """Test text that fits in a single chunk."""
        text = "Short text"
        splitter = FixedRecursiveCharacterTextSplitter(fixed_separator="\n\n", chunk_size=100, chunk_overlap=10)

        result = splitter.split_text(text)

        assert len(result) == 1
        assert result[0] == text

    def test_double_slash_n(self):
        data = "chunk 1\n\nsubchunk 1.\nsubchunk 2.\n\n---\n\nchunk 2\n\nsubchunk 1\nsubchunk 2."
        separator = "\\n\\n---\\n\\n"
        splitter = FixedRecursiveCharacterTextSplitter(fixed_separator=separator)
        chunks = splitter.split_text(data)
        assert chunks == ["chunk 1\n\nsubchunk 1.\nsubchunk 2.", "chunk 2\n\nsubchunk 1\nsubchunk 2."]

    def test_recursive_split_keep_separator_and_recursive_fallback(self):
        """Cover keep-separator split branch and recursive _split_text fallback."""
        text = "short." + ("x" * 60)
        splitter = FixedRecursiveCharacterTextSplitter(
            fixed_separator="",
            separators=[".", " ", ""],
            chunk_size=10,
            chunk_overlap=2,
            keep_separator=True,
        )

        chunks = splitter.recursive_split_text(text)

        assert chunks
        assert any("short." in chunk for chunk in chunks)
        assert any(len(chunk) <= 12 for chunk in chunks)

    def test_recursive_split_newline_separator_filtering(self):
        """Cover newline-specific empty filtering branch."""
        text = "line1\n\nline2\n\nline3"
        splitter = FixedRecursiveCharacterTextSplitter(
            fixed_separator="",
            separators=["\n", ""],
            chunk_size=50,
            chunk_overlap=5,
        )

        chunks = splitter.recursive_split_text(text)

        assert chunks
        assert all(chunk != "" for chunk in chunks)
        assert chunks == ["line1\n\nline2\n\nline3"]
        assert "line1" in "".join(chunks)
        assert "line2" in "".join(chunks)
        assert "line3" in "".join(chunks)

    def test_recursive_split_without_new_separator_appends_long_chunk(self):
        """Cover branch where no further separators exist and long split is appended directly."""
        text = "aa\n" + ("b" * 40)
        splitter = FixedRecursiveCharacterTextSplitter(
            fixed_separator="",
            separators=["\n"],
            chunk_size=10,
            chunk_overlap=2,
        )

        chunks = splitter.recursive_split_text(text)

        assert "aa" in chunks
        assert any(len(chunk) >= 40 for chunk in chunks)


class TestMetadataPreservation:
    """
    Test metadata preservation across different splitters.

    Metadata preservation is critical for RAG systems as it allows tracking
    the source, author, timestamps, and other contextual information for
    each chunk. All chunks derived from a document should inherit its metadata.
    """

    def test_overlapping_chunks_keep_source_metadata_and_offsets(self) -> None:
        splitter = RecursiveCharacterTextSplitter(chunk_size=4, chunk_overlap=2, separators=[""], add_start_index=True)
        docs = splitter.create_documents(["abcdefgh"], [{"source": "a", "tags": ["test"]}])
        assert [(doc.page_content, doc.metadata) for doc in docs] == [
            ("abcd", {"source": "a", "tags": ["test"], "start_index": 0}),
            ("cdef", {"source": "a", "tags": ["test"], "start_index": 2}),
            ("efgh", {"source": "a", "tags": ["test"], "start_index": 4}),
        ]


class TestEdgeCases:
    """Test edge cases and boundary conditions."""

    def test_chunk_size_equals_text_length(self):
        """Test when chunk size equals text length."""
        text = "Exact size text"
        splitter = RecursiveCharacterTextSplitter(chunk_size=len(text), chunk_overlap=0)

        result = splitter.split_text(text)

        assert len(result) == 1
        assert result[0] == text

    def test_very_small_chunk_size(self):
        """Test with very small chunk size."""
        text = "Test text"
        splitter = RecursiveCharacterTextSplitter(chunk_size=3, chunk_overlap=1)

        result = splitter.split_text(text)

        assert len(result) > 1
        assert all(len(chunk) <= 5 for chunk in result)  # Allow for overlap

    def test_unicode_text(self):
        """Test splitting text with unicode characters."""
        text = "Hello 世界 🌍 مرحبا"
        splitter = RecursiveCharacterTextSplitter(chunk_size=20, chunk_overlap=3)

        result = splitter.split_text(text)

        assert len(result) > 0
        # Verify unicode is preserved
        combined = " ".join(result)
        assert "世界" in combined or "世" in combined

    @pytest.mark.parametrize("text", ["\n\n\n\n", "     "])
    def test_blank_text_produces_no_chunks(self, text: str) -> None:
        splitter = RecursiveCharacterTextSplitter(chunk_size=10, chunk_overlap=2)
        assert splitter.split_text(text) == []

    def test_mixed_separators(self):
        """Test text with mixed separator types."""
        text = "Para1\n\nPara2\nLine\n\n\nPara3"
        splitter = RecursiveCharacterTextSplitter(chunk_size=50, chunk_overlap=5)

        result = splitter.split_text(text)

        assert len(result) > 0
        combined = "".join(result)
        assert "Para1" in combined
        assert "Para2" in combined
        assert "Para3" in combined

    def test_single_character_text(self):
        """Test splitting single character."""
        text = "A"
        splitter = RecursiveCharacterTextSplitter(chunk_size=10, chunk_overlap=2)

        result = splitter.split_text(text)

        assert len(result) == 1
        assert result[0] == "A"

    def test_multiple_documents_different_sizes(self):
        """Test splitting multiple documents of different sizes."""
        splitter = RecursiveCharacterTextSplitter(chunk_size=30, chunk_overlap=5)

        docs = [
            Document(page_content="Short", metadata={"id": 1}),
            Document(
                page_content="This is a much longer document that will be split",
                metadata={"id": 2},
            ),
            Document(page_content="Medium length doc", metadata={"id": 3}),
        ]

        result = splitter.split_documents(docs)

        # Verify all documents are processed
        assert len(result) >= 3
        # Verify metadata is preserved
        ids = [doc.metadata.get("id") for doc in result]
        assert 1 in ids
        assert 2 in ids
        assert 3 in ids


class TestIntegrationScenarios:
    """Test realistic integration scenarios."""

    def test_document_processing_pipeline(self):
        """Test complete document processing pipeline."""
        # Simulate a document processing workflow
        splitter = RecursiveCharacterTextSplitter(chunk_size=100, chunk_overlap=20, add_start_index=True)

        # Original documents with metadata
        original_docs = [
            Document(
                page_content="First document with multiple paragraphs.\n\nSecond paragraph here.\n\nThird paragraph.",
                metadata={"source": "doc1.txt", "author": "Alice"},
            ),
            Document(
                page_content="Second document content.\n\nMore content here.",
                metadata={"source": "doc2.txt", "author": "Bob"},
            ),
        ]

        # Split documents
        split_docs = splitter.split_documents(original_docs)

        # Verify results - documents may fit in single chunks if small enough
        assert len(split_docs) >= len(original_docs)  # At least as many chunks as original docs
        assert all(isinstance(doc, Document) for doc in split_docs)
        assert all("start_index" in doc.metadata for doc in split_docs)
        assert all("source" in doc.metadata for doc in split_docs)
        assert all("author" in doc.metadata for doc in split_docs)

    def test_multilingual_document_splitting(self, multilingual_text):
        """Test splitting multilingual documents."""
        splitter = RecursiveCharacterTextSplitter(chunk_size=30, chunk_overlap=5)

        result = splitter.split_text(multilingual_text)

        assert len(result) > 0
        # Verify content is preserved
        combined = " ".join(result)
        assert "English" in combined or "Eng" in combined

    def test_large_document_chunking(self):
        """Test chunking of large documents."""
        # Create a large document
        large_text = "\n\n".join([f"Paragraph {i} with some content." for i in range(100)])

        splitter = RecursiveCharacterTextSplitter(chunk_size=200, chunk_overlap=50)

        result = splitter.split_text(large_text)

        # Verify efficient chunking
        assert len(result) > 10
        assert all(len(chunk) <= 250 for chunk in result)  # Allow some tolerance


class TestPerformanceAndLimits:
    """Test performance characteristics and limits."""

    def test_many_small_chunks(self):
        """Test creating many small chunks."""
        text = " ".join([f"w{i}" for i in range(1000)])
        splitter = RecursiveCharacterTextSplitter(chunk_size=20, chunk_overlap=5)

        result = splitter.split_text(text)

        # Should create many chunks
        assert len(result) > 50
        assert all(isinstance(chunk, str) for chunk in result)

    def test_deeply_nested_splitting(self):
        """
        Test that recursive splitting works for deeply nested cases.

        This test verifies that the splitter can handle text that requires
        multiple levels of recursive splitting (paragraph -> line -> word -> character).
        """
        # Text that requires multiple levels of splitting
        text = "word1" + "x" * 100 + "word2" + "y" * 100 + "word3"

        splitter = RecursiveCharacterTextSplitter(chunk_size=30, chunk_overlap=5)

        result = splitter.split_text(text)

        assert len(result) > 3
        # Verify all content is present
        combined = "".join(result)
        assert "word1" in combined
        assert "word2" in combined
        assert "word3" in combined


class TestAdvancedSplittingScenarios:
    """
    Test advanced and complex splitting scenarios.

    This test class covers edge cases and advanced use cases that may occur
    in production environments, including structured documents, special
    formatting, and boundary conditions.
    """

    def test_markdown_document_splitting(self, markdown_text):
        """
        Test splitting of markdown formatted documents.

        Markdown documents have hierarchical structure with headers and sections.
        This test verifies that the splitter respects document structure while
        maintaining readability of chunks.
        """
        splitter = RecursiveCharacterTextSplitter(chunk_size=150, chunk_overlap=20, keep_separator=True)

        result = splitter.split_text(markdown_text)

        # Should create multiple chunks
        assert len(result) > 0

        # Verify markdown structure is somewhat preserved
        combined = "\n".join(result)
        assert "#" in combined  # Headers should be present
        assert "Section" in combined

        # Each chunk should be within size limits
        assert all(len(chunk) <= 200 for chunk in result)

    @pytest.mark.parametrize(
        "paragraph",
        [
            "def hello():\n    return True",
            "<p>First <b>paragraph</b></p>",
            '{"title": "API", "version": 1}',
            "GET /users\n- id\n- email",
            'She said, "Keep this line."',
            "| Product | Price |\n| Tea | 2 |",
            "https://example.org/path?q=1",
            "From: user@example.org\nSubject: Hi",
        ],
    )
    def test_paragraph_boundary_keeps_structured_content_intact(self, paragraph: str) -> None:
        splitter = RecursiveCharacterTextSplitter(chunk_size=len(paragraph) + 3, chunk_overlap=0)
        assert splitter.split_text(f"Introduction\n\n{paragraph}\n\nConclusion") == [
            "Introduction",
            paragraph,
            "Conclusion",
        ]


class TestSplitterConfiguration:
    """
    Test various configuration options for text splitters.

    This class tests different parameter combinations and configurations
    to ensure splitters behave correctly under various settings.
    """

    def test_custom_length_function(self):
        """
        Test using a custom length function.

        The splitter allows custom length functions for specialized
        counting (e.g., word count instead of character count).
        """

        # Custom length function that counts words
        def word_count_length(texts: list[str]) -> list[int]:
            return [len(text.split()) for text in texts]

        splitter = RecursiveCharacterTextSplitter(
            chunk_size=10,  # 10 words
            chunk_overlap=2,  # 2 words overlap
            length_function=word_count_length,
        )

        text = " ".join([f"word{i}" for i in range(30)])
        result = splitter.split_text(text)

        # Should create multiple chunks based on word count
        assert len(result) > 1
        # Each chunk should have roughly 10 words or fewer
        for chunk in result:
            word_count = len(chunk.split())
            assert word_count <= 15  # Allow some tolerance

    @pytest.mark.parametrize(
        ("separators", "expected"),
        [
            ([":", ";", ""], ["aa:", "bb;cc:", "dd"]),
            ([";", ":", ""], ["aa:bb;", "cc:dd"]),
        ],
    )
    def test_first_matching_separator_wins(self, separators: list[str], expected: list[str]) -> None:
        splitter = RecursiveCharacterTextSplitter(chunk_size=7, chunk_overlap=0, separators=separators)
        assert splitter.split_text("aa:bb;cc:dd") == expected

    def test_separator_regex_patterns(self):
        """
        Test using regex patterns as separators.

        Separators can be regex patterns for more sophisticated splitting.
        """
        # Text with multiple spaces and tabs
        text = "Word1    Word2\t\tWord3   Word4\tWord5"

        splitter = RecursiveCharacterTextSplitter(
            chunk_size=20,
            chunk_overlap=3,
            separators=[r"\s+", ""],  # Split on any whitespace
        )

        result = splitter.split_text(text)

        assert len(result) > 0
        # Verify words are split
        combined = " ".join(result)
        assert "Word" in combined


class TestErrorHandlingAndRobustness:
    """
    Test error handling and robustness of splitters.

    This class tests how splitters handle invalid inputs, edge cases,
    and error conditions.
    """

    def test_very_large_chunk_size(self):
        """
        Test splitter with chunk size larger than any reasonable text.

        When chunk size is very large, text should remain unsplit.
        """
        text = "This is a short text."
        splitter = RecursiveCharacterTextSplitter(chunk_size=1000000, chunk_overlap=100)

        result = splitter.split_text(text)

        # Should return single chunk
        assert len(result) == 1
        assert result[0] == text

    def test_chunk_size_one(self):
        """
        Test splitter with minimum chunk size of 1.

        This extreme case should split text character by character.
        """
        text = "ABC"
        splitter = RecursiveCharacterTextSplitter(chunk_size=1, chunk_overlap=0)

        result = splitter.split_text(text)

        # Should split into individual characters
        assert len(result) >= 3
        # Verify all content is preserved
        combined = "".join(result)
        assert "A" in combined
        assert "B" in combined
        assert "C" in combined

    def test_special_unicode_characters(self):
        """
        Test handling of special unicode characters.

        Splitters should handle emojis, special symbols, and other
        unicode characters without issues.
        """
        text = "Hello 👋 World 🌍 Test 🚀 Data 📊 End 🎉"
        splitter = RecursiveCharacterTextSplitter(chunk_size=20, chunk_overlap=5)

        result = splitter.split_text(text)

        assert len(result) > 0
        # Verify unicode is preserved
        combined = " ".join(result)
        assert "Hello" in combined
        assert "World" in combined

    def test_control_characters(self):
        """
        Test handling of control characters.

        Text may contain tabs, carriage returns, and other control
        characters that should be handled properly.
        """
        text = "Line1\r\nLine2\tTabbed\r\nLine3"
        splitter = RecursiveCharacterTextSplitter(chunk_size=30, chunk_overlap=5)

        result = splitter.split_text(text)

        assert len(result) > 0
        # Verify content is preserved
        combined = "".join(result)
        assert "Line1" in combined
        assert "Line2" in combined

    def test_repeated_separators(self):
        """
        Test text with many repeated separators.

        Multiple consecutive separators should be handled without
        creating empty chunks.
        """
        text = "Word1\n\n\n\n\nWord2\n\n\n\nWord3"
        splitter = RecursiveCharacterTextSplitter(chunk_size=50, chunk_overlap=5)

        result = splitter.split_text(text)

        assert len(result) > 0
        # Should not have empty chunks
        assert all(len(chunk.strip()) > 0 for chunk in result)

    def test_documents_with_empty_metadata(self):
        """
        Test splitting documents with empty metadata.

        Documents may have empty metadata dict, which should be handled
        properly and preserved in chunks.
        """
        splitter = RecursiveCharacterTextSplitter(chunk_size=30, chunk_overlap=5)

        # Create documents with empty metadata
        docs = [Document(page_content="Content here", metadata={})]

        result = splitter.split_documents(docs)

        assert len(result) > 0
        # Metadata should be dict (empty dict is valid)
        for doc in result:
            assert isinstance(doc.metadata, dict)


class TestPerformanceCharacteristics:
    """
    Test performance-related characteristics of splitters.

    These tests verify that splitters perform efficiently and handle
    large-scale operations appropriately.
    """

    def test_long_text_can_be_reconstructed_without_overlap(self) -> None:
        text = string.ascii_lowercase * 100
        splitter = RecursiveCharacterTextSplitter(chunk_size=100, chunk_overlap=0)
        assert splitter.split_text(text) == [text[i : i + 100] for i in range(0, len(text), 100)]

    def test_deterministic_splitting(self):
        """
        Test that splitting is deterministic.

        Running the same splitter on the same text multiple times
        should produce identical results.
        """
        text = "Consistent text for deterministic testing. " * 5
        splitter = RecursiveCharacterTextSplitter(chunk_size=50, chunk_overlap=10)

        result1 = splitter.split_text(text)
        result2 = splitter.split_text(text)
        result3 = splitter.split_text(text)

        # All results should be identical
        assert result1 == result2
        assert result2 == result3

    def test_chunk_count_estimation(self):
        """
        Test that chunk count is reasonable for given text length.

        The number of chunks should be proportional to text length
        and inversely proportional to chunk size.
        """
        base_text = "Word " * 100

        # Small chunks should create more chunks
        splitter_small = RecursiveCharacterTextSplitter(chunk_size=20, chunk_overlap=5)
        result_small = splitter_small.split_text(base_text)

        # Large chunks should create fewer chunks
        splitter_large = RecursiveCharacterTextSplitter(chunk_size=100, chunk_overlap=5)
        result_large = splitter_large.split_text(base_text)

        # Small chunk size should produce more chunks
        assert len(result_small) > len(result_large)


class TestSplitTextWithRegexParametrized:
    @pytest.mark.parametrize(
        ("text", "separator", "keep_separator", "expected"),
        [
            pytest.param("a,,b", ",", True, ["a,", ",", "b"], id="keeps-delimiters"),
            pytest.param("a,,b", ",", False, ["a", "b"], id="drops-delimiters"),
            pytest.param("a.b.c", ".", True, ["a.", "b.", "c"], id="keeps-literal-dots"),
            pytest.param("a.b.c", r"\.", False, ["a", "b", "c"], id="splits-on-escaped-dots"),
            pytest.param("abc", ",", True, ["abc"], id="separator-absent"),
            pytest.param("", ",", True, [], id="empty-text"),
            pytest.param("a\nb", "", True, ["a", "\n", "b"], id="empty-separator-splits-chars"),
            pytest.param("a\nb", "", False, ["a", "\n", "b"], id="empty-separator-keeps-newlines"),
        ],
    )
    def test_split_text_with_regex(self, text: str, separator: str, keep_separator: bool, expected: list[str]):
        assert _split_text_with_regex(text, separator, keep_separator) == expected


def test_text_splitter_rejects_overlap_larger_than_chunk_size():
    with pytest.raises(ValueError, match="larger chunk overlap"):
        RecursiveCharacterTextSplitter(chunk_size=10, chunk_overlap=20)


class TestRecursiveCharacterTextSplitterCoreCases:
    def test_split_text_keeps_short_text_intact(self):
        splitter = RecursiveCharacterTextSplitter(chunk_size=10, chunk_overlap=0)
        assert splitter.split_text("aaa\n\nbbb") == ["aaa\n\nbbb"]

    def test_split_text_at_paragraph_separator(self):
        splitter = RecursiveCharacterTextSplitter(chunk_size=8, chunk_overlap=0)
        assert splitter.split_text("alpha\n\nbeta") == ["alpha", "beta"]

    def test_split_text_recurses_to_word_level(self):
        splitter = RecursiveCharacterTextSplitter(chunk_size=8, chunk_overlap=0)
        assert splitter.split_text("short text with several words inside") == [
            "short",
            "text",
            "with",
            "several",
            "words",
            "inside",
        ]

    def test_split_text_word_separator_with_explicit_separators(self):
        splitter = RecursiveCharacterTextSplitter(chunk_size=4, chunk_overlap=0, separators=[" "])
        assert splitter.split_text("aaaa bbbb cccc dddd") == ["aaaa ", "bbbb ", "cccc ", "dddd"]

    def test_split_text_chunk_overlap_produces_shared_words(self):
        splitter = RecursiveCharacterTextSplitter(chunk_size=5, chunk_overlap=3, separators=[" "])
        assert splitter.split_text("a b c d e f") == ["a b", "b c", "c d", "d e f"]

    def test_oversized_chunk_without_separator_is_kept_whole(self):
        splitter = RecursiveCharacterTextSplitter(chunk_size=6, chunk_overlap=0, separators=[" "])
        chunks = splitter.split_text("toolongword short")
        assert chunks == ["toolongword ", "short"]

    def test_split_documents_preserves_metadata(self):
        splitter = RecursiveCharacterTextSplitter(chunk_size=8, chunk_overlap=0)
        documents = [
            Document(page_content="alpha\n\nbeta", metadata={"source": "a"}),
            Document(page_content="gamma", metadata={"source": "b"}),
        ]
        result = splitter.split_documents(documents)
        assert [(doc.page_content, doc.metadata) for doc in result] == [
            ("alpha", {"source": "a"}),
            ("beta", {"source": "a"}),
            ("gamma", {"source": "b"}),
        ]


class TestCreateDocuments:
    def test_metadata_is_mapped_per_text(self):
        splitter = RecursiveCharacterTextSplitter(chunk_size=8, chunk_overlap=0)
        docs = splitter.create_documents(["p1 p2", "p3"], [{"source": "x"}, {"source": "y"}])
        assert [(doc.page_content, doc.metadata) for doc in docs] == [
            ("p1 p2", {"source": "x"}),
            ("p3", {"source": "y"}),
        ]

    def test_add_start_index_records_chunk_offsets(self):
        splitter = RecursiveCharacterTextSplitter(chunk_size=6, chunk_overlap=0, add_start_index=True)
        docs = splitter.create_documents(["alpha beta gamma"])
        assert [(doc.page_content, doc.metadata["start_index"]) for doc in docs] == [
            ("alpha", 0),
            ("beta", 6),
            ("gamma", 11),
        ]

    def test_metadata_is_deep_copied_between_chunks(self):
        splitter = RecursiveCharacterTextSplitter(chunk_size=6, chunk_overlap=0)
        docs = splitter.create_documents(["alpha beta gamma"], [{"k": "v"}])
        assert len(docs) == 3
        docs[0].metadata["k"] = "changed"
        assert [doc.metadata["k"] for doc in docs] == ["changed", "v", "v"]


def test_text_splitter_is_abstract():
    with pytest.raises(TypeError):
        TextSplitter()
