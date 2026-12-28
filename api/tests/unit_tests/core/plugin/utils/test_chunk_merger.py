from collections.abc import Generator

import pytest

from core.agent.entities import AgentInvokeMessage
from core.plugin.utils.chunk_merger import FileChunk, merge_blob_chunks
from core.tools.entities.tool_entities import ToolInvokeMessage


def _stream[T: ToolInvokeMessage | AgentInvokeMessage](*messages: T) -> Generator[T]:
    yield from messages


def _chunk(
    blob: bytes,
    *,
    total_length: int,
    file_id: str = "file",
    sequence: int = 0,
    end: bool = False,
    meta: dict[str, object] | None = None,
) -> ToolInvokeMessage:
    return ToolInvokeMessage(
        type=ToolInvokeMessage.MessageType.BLOB_CHUNK,
        message=ToolInvokeMessage.BlobChunkMessage(
            id=file_id, sequence=sequence, total_length=total_length, blob=blob, end=end
        ),
        meta=meta,
    )


def _blob(blob: bytes, meta: dict[str, object] | None = None) -> ToolInvokeMessage:
    return ToolInvokeMessage(
        type=ToolInvokeMessage.MessageType.BLOB, message=ToolInvokeMessage.BlobMessage(blob=blob), meta=meta
    )


def _text(text: str) -> ToolInvokeMessage:
    return ToolInvokeMessage(
        type=ToolInvokeMessage.MessageType.TEXT, message=ToolInvokeMessage.TextMessage(text=text), meta={"text": text}
    )


def test_file_chunk_allocates_exactly_the_declared_size() -> None:
    chunk = FileChunk(1024)

    assert chunk.total_length == 1024
    assert chunk.bytes_written == 0
    assert len(chunk.data) == 1024


@pytest.mark.parametrize("require_complete", [False, True])
def test_merge_blob_chunks_reassembles_interleaved_files_and_passes_other_messages_through(
    require_complete: bool,
) -> None:
    meta_a: dict[str, object] = {"file": "a"}
    meta_b: dict[str, object] = {"file": "b"}
    meta_c: dict[str, object] = {"file": "c"}

    result = list(
        merge_blob_chunks(
            _stream(
                _text("before"),
                _chunk(b"Hello", file_id="a", sequence=0, total_length=10, meta=meta_a),
                _chunk(b"12", file_id="b", sequence=0, total_length=4, meta=meta_b),
                _chunk(b"", file_id="a", sequence=1, total_length=10, meta=meta_a),
                _text("between"),
                _chunk(b"single", file_id="c", total_length=6, end=True, meta=meta_c),
                _chunk(b"34", file_id="b", sequence=1, total_length=4, end=True, meta=meta_b),
                _chunk(b"World", file_id="a", sequence=2, total_length=10, end=True, meta=meta_a),
                _text("after"),
            ),
            require_complete=require_complete,
        )
    )

    assert result == [
        _text("before"),
        _text("between"),
        _blob(b"single", meta_c),
        _blob(b"1234", meta_b),
        _blob(b"HelloWorld", meta_a),
        _text("after"),
    ]


def test_merge_blob_chunks_keeps_agent_message_type() -> None:
    result = list(
        merge_blob_chunks(
            _stream(
                AgentInvokeMessage(
                    type=AgentInvokeMessage.MessageType.BLOB_CHUNK,
                    message=AgentInvokeMessage.BlobChunkMessage(
                        id="file", sequence=0, total_length=9, blob=b"Agent", end=False
                    ),
                ),
                AgentInvokeMessage(
                    type=AgentInvokeMessage.MessageType.BLOB_CHUNK,
                    message=AgentInvokeMessage.BlobChunkMessage(
                        id="file", sequence=1, total_length=9, blob=b"Data", end=True
                    ),
                ),
            )
        )
    )

    assert result == [
        AgentInvokeMessage(
            type=AgentInvokeMessage.MessageType.BLOB, message=AgentInvokeMessage.BlobMessage(blob=b"AgentData")
        )
    ]


@pytest.mark.parametrize("total_length", [8, 10])
def test_merge_blob_chunks_returns_only_received_bytes_when_declared_size_is_wrong(total_length: int) -> None:
    """Without require_complete, a wrong declared size neither pads nor truncates the data."""
    result = list(
        merge_blob_chunks(
            _stream(
                _chunk(b"Hello", sequence=0, total_length=total_length),
                _chunk(b"Data", sequence=1, total_length=total_length, end=True),
            )
        )
    )

    assert result == [_blob(b"HelloData")]


@pytest.mark.parametrize(
    ("sequence", "total_length", "end", "error"),
    [
        pytest.param(0, 5, False, "Plugin file stream ended before the final chunk", id="missing-final-chunk"),
        pytest.param(0, 6, True, "Plugin file chunks have an invalid sequence or length", id="too-few-bytes"),
        pytest.param(0, 4, True, "Plugin file chunks have an invalid sequence or length", id="too-many-bytes"),
        pytest.param(0, 4, False, "Plugin file chunks have an invalid sequence or length", id="too-many-before-end"),
        pytest.param(1, 5, True, "Plugin file chunks have an invalid sequence or length", id="wrong-first-sequence"),
    ],
)
def test_merge_blob_chunks_rejects_incomplete_or_invalid_streams_when_required(
    sequence: int, total_length: int, end: bool, error: str
) -> None:
    response = _stream(_chunk(b"hello", sequence=sequence, total_length=total_length, end=end))

    with pytest.raises(ValueError, match=f"^{error}$"):
        next(merge_blob_chunks(response, require_complete=True))


@pytest.mark.parametrize(
    ("sequence", "total_length"),
    [pytest.param(0, 10, id="repeated-sequence"), pytest.param(1, 11, id="changed-declared-size")],
)
def test_merge_blob_chunks_rejects_inconsistent_following_chunk_when_required(sequence: int, total_length: int) -> None:
    response = _stream(
        _chunk(b"Hello", sequence=0, total_length=10),
        _chunk(b"World", sequence=sequence, total_length=total_length, end=True),
    )

    with pytest.raises(ValueError, match="^Plugin file chunks have an invalid sequence or length$"):
        next(merge_blob_chunks(response, require_complete=True))


def test_merge_blob_chunks_accepts_sizes_equal_to_the_limits() -> None:
    response = _stream(
        _chunk(b"x" * 500, sequence=0, total_length=1000),
        _chunk(b"y" * 500, sequence=1, total_length=1000, end=True),
    )

    result = list(merge_blob_chunks(response, max_file_size=1000, max_chunk_size=500))

    assert result == [_blob(b"x" * 500 + b"y" * 500)]


def test_merge_blob_chunks_accepts_default_sized_chunks() -> None:
    parts = [bytes([i]) * 8192 for i in range(3)]

    result = list(
        merge_blob_chunks(
            _stream(*[_chunk(part, sequence=i, total_length=3 * 8192, end=i == 2) for i, part in enumerate(parts)])
        )
    )

    assert result == [_blob(b"".join(parts))]


def test_merge_blob_chunks_rejects_chunk_above_default_limit() -> None:
    response = _stream(_chunk(b"x" * 8193, total_length=8193, end=True))

    with pytest.raises(ValueError, match=r"^File chunk is too large which reached the limit of 8\.0KB$"):
        next(merge_blob_chunks(response))


def test_merge_blob_chunks_rejects_received_bytes_above_file_limit() -> None:
    """The limit applies to the bytes received so far, even when the declared size is small."""
    max_file_size = 1024 * 1024
    response = _stream(
        _chunk(b"x" * max_file_size, sequence=0, total_length=100),
        _chunk(b"x", sequence=1, total_length=100, end=True),
    )

    with pytest.raises(ValueError, match=r"^File is too large which reached the limit of 1\.0MB$"):
        next(merge_blob_chunks(response, max_file_size=max_file_size, max_chunk_size=max_file_size))


def test_merge_blob_chunks_rejects_declared_size_above_limit() -> None:
    max_file_size = 1024 * 1024
    response = _stream(_chunk(b"x", total_length=max_file_size + 1))

    with pytest.raises(ValueError, match=r"^File is too large which reached the limit of 1\.0MB$"):
        next(merge_blob_chunks(response, max_file_size=max_file_size))


def test_merge_blob_chunks_rejects_absurd_declared_size_before_allocating() -> None:
    """Allocating this buffer would raise MemoryError or OverflowError instead of ValueError."""
    response = _stream(_chunk(b"x", total_length=2**62))

    with pytest.raises(ValueError, match=r"^File is too large which reached the limit of 30\.0MB$"):
        next(merge_blob_chunks(response))
