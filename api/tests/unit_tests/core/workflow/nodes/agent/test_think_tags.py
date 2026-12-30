import pytest

from core.workflow.nodes.agent.think_tags import (
    ThinkStreamState,
    close_unclosed_think_tags,
    has_unclosed_think,
    normalize_think_chunk,
)


def test_has_unclosed_think() -> None:
    assert not has_unclosed_think("")
    assert not has_unclosed_think("plain answer")
    assert has_unclosed_think("<think>reasoning")
    assert not has_unclosed_think("<think>reasoning</think>answer")
    assert has_unclosed_think("<think>first</think><think>second")
    assert not has_unclosed_think("<THINK>case sensitive")


def test_close_unclosed_think_tags() -> None:
    assert close_unclosed_think_tags("plain") == "plain"
    assert close_unclosed_think_tags("<think>open") == "<think>open</think>"
    assert close_unclosed_think_tags("<think>first<think>second") == "<think>first</think><think>second</think>"
    assert close_unclosed_think_tags("<think>   <think>inner</think>") == "<think>   inner</think>"
    assert close_unclosed_think_tags("<think>done</think>answer") == "<think>done</think>answer"


def test_normalize_think_chunk_tracks_state() -> None:
    repaired, inside, has_content = normalize_think_chunk("<think>step 1", inside=False, content_since_open=False)
    assert repaired == "<think>step 1"
    assert inside is True
    assert has_content is True

    repaired, inside, has_content = normalize_think_chunk(
        "<think>step 2</think>",
        inside=inside,
        content_since_open=has_content,
    )
    assert repaired == "</think><think>step 2</think>"
    assert inside is False
    assert has_content is False


@pytest.mark.parametrize(
    "chunks",
    [
        ["<", "think", ">reason"],
        ["<thi", "nk>reason"],
    ],
)
def test_stream_state_closes_split_open_tag(chunks: list[str]) -> None:
    state = ThinkStreamState()
    emitted = [state.feed_text(chunk) for chunk in chunks]
    closed = state.close_if_open()

    assert closed == "</think>"
    assert "".join(emitted) + closed == state.text == "<think>reason</think>"
    assert state.close_if_open() is None


def test_stream_state_flush_closes_split_open_tag() -> None:
    state = ThinkStreamState()
    emitted = [state.feed_text("<thi"), state.feed_text("nk>reason")]
    flushed = state.flush(close_if_open=True)

    assert flushed == "</think>"
    assert "".join(emitted) + flushed == state.text == "<think>reason</think>"
    assert state.flush(close_if_open=True) == ""


@pytest.mark.parametrize(
    "chunks",
    [
        ["<think>thought</thi", "nk>Final answer"],
        ["<think>thought</", "think", ">Final answer"],
    ],
)
def test_stream_state_recognizes_split_close_tag(chunks: list[str]) -> None:
    state = ThinkStreamState()
    emitted = [state.feed_text(chunk) for chunk in chunks]

    assert state.inside is False
    assert state.close_if_open() is None
    assert state.flush(close_if_open=True) == ""
    assert "".join(emitted) == state.text == "<think>thought</think>Final answer"


def test_stream_state_repairs_split_nested_open_tag() -> None:
    state = ThinkStreamState()
    emitted = [state.feed_text("<think>step 1<thi"), state.feed_text("nk>step 2</think>")]
    flushed = state.flush(close_if_open=True)

    assert flushed == ""
    assert "".join(emitted) == state.text == "<think>step 1</think><think>step 2</think>"


def test_stream_state_collapses_split_empty_nested_open_tag() -> None:
    state = ThinkStreamState()
    emitted = [state.feed_text("<think><thi"), state.feed_text("nk>inner</think>")]
    flushed = state.flush(close_if_open=True)

    assert flushed == ""
    assert "".join(emitted) == state.text == "<think>inner</think>"


@pytest.mark.parametrize(
    ("chunks", "expected", "close_if_open"),
    [
        (["x < y"], "x < y", True),
        (["end <"], "end <", True),
        (["</div"], "</div", True),
        (["a <<thi", "nk>b"], "a <<think>b</think>", True),
        (["<thi", "x"], "<thix", True),
        (["</thi", ""], "</thi", False),
        (["<think>abc <"], "<think>abc <", False),
        (["<think>abc <"], "<think>abc <</think>", True),
    ],
)
def test_stream_state_preserves_partial_prefixes(
    chunks: list[str],
    expected: str,
    close_if_open: bool,
) -> None:
    state = ThinkStreamState()
    emitted = [state.feed_text(chunk) for chunk in chunks]
    flushed = state.flush(close_if_open=close_if_open)

    assert "".join(emitted) + flushed == state.text == expected


def test_stream_state_close_if_open_drains_pending_prefix_when_outside() -> None:
    state = ThinkStreamState()
    first = state.feed_text("score <")
    assert first == "score "

    drained = state.close_if_open()
    assert drained == "<"
    assert state.text == "score <"
    assert state.close_if_open() is None


@pytest.mark.parametrize(
    "sample",
    [
        "",
        "plain text",
        "x < y",
        "end <",
        "</div",
        "</thi",
        "<think>reasoning",
        "<think>thought</think>Final answer",
        "<think>step 1<think>step 2</think>",
        "<think>   <think>inner</think>",
        "a <<think>b</think> c < d",
        "<think>abc <",
    ],
)
def test_stream_state_chunk_boundary_invariance(sample: str) -> None:
    expected = close_unclosed_think_tags(sample)

    # 1-character chunks
    char_state = ThinkStreamState()
    char_out = "".join(char_state.feed_text(ch) for ch in sample) + char_state.flush(close_if_open=True)
    assert char_out == char_state.text == expected

    # Every possible 2-chunk split
    for split_idx in range(len(sample) + 1):
        split_state = ThinkStreamState()
        split_out = (
            split_state.feed_text(sample[:split_idx])
            + split_state.feed_text(sample[split_idx:])
            + split_state.flush(close_if_open=True)
        )
        assert split_out == split_state.text == expected
