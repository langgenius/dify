"""Regression tests for think tags split across stream chunks.

A reasoning model's stream is tokenised, so an opening or closing tag can be
split between two chunks. The stream state has to recognise the tag anyway,
close an open block when the stream ends, and keep plain text that only ends in
a tag prefix intact.
"""

import pytest

from core.workflow.nodes.agent.think_tags import (
    THINK_CLOSE,
    THINK_OPEN,
    ThinkStreamState,
    close_unclosed_think_tags,
)


def run_stream(chunks: list[str]) -> tuple[ThinkStreamState, str]:
    """Feed the chunks in order and return the state plus everything a caller emits."""
    state = ThinkStreamState()
    emitted = [state.feed_text(chunk) for chunk in chunks]
    tail = state.close_if_open()
    if tail is not None:
        emitted.append(tail)
    return state, "".join(emitted)


def test_opening_tag_split_across_chunks_opens_the_block() -> None:
    state = ThinkStreamState()
    assert state.feed_text(THINK_OPEN[:4]) == ""
    assert state.feed_text(THINK_OPEN[4:] + "internal reasoning") == THINK_OPEN + "internal reasoning"
    assert state.inside is True
    assert state.close_if_open() == THINK_CLOSE
    assert state.text == THINK_OPEN + "internal reasoning" + THINK_CLOSE


def test_closing_tag_split_across_chunks_closes_the_block() -> None:
    state = ThinkStreamState()
    state.feed_text(THINK_OPEN + "thought" + THINK_CLOSE[:5])
    assert state.feed_text(THINK_CLOSE[5:] + "Final answer") == THINK_CLOSE + "Final answer"
    assert state.inside is False
    assert state.close_if_open() is None
    assert state.text == THINK_OPEN + "thought" + THINK_CLOSE + "Final answer"


def test_nested_opening_tag_split_across_chunks_is_repaired() -> None:
    state = ThinkStreamState()
    state.feed_text(THINK_OPEN + "step 1" + THINK_OPEN[:4])
    assert state.feed_text(THINK_OPEN[4:] + "step 2") == THINK_CLOSE + THINK_OPEN + "step 2"
    assert state.text == THINK_OPEN + "step 1" + THINK_CLOSE + THINK_OPEN + "step 2"
    assert state.close_if_open() == THINK_CLOSE


def test_partial_prefix_that_never_completes_is_emitted_unchanged() -> None:
    state = ThinkStreamState()
    assert state.feed_text(THINK_OPEN[:4]) == ""
    assert state.feed_text("x") == THINK_OPEN[:4] + "x"
    assert state.inside is False
    assert state.close_if_open() is None
    assert state.text == THINK_OPEN[:4] + "x"


@pytest.mark.parametrize("tail_text", ["score <", "</div", "x </", "a <thin"])
def test_plain_text_ending_in_a_tag_prefix_keeps_every_character(tail_text: str) -> None:
    state, emitted = run_stream([tail_text])
    assert emitted == tail_text
    assert state.text == tail_text


def test_every_emitted_chunk_adds_up_to_the_final_text() -> None:
    chunks = ["Intro ", THINK_OPEN + "reasoning", THINK_CLOSE + " answer ", "score <"]
    state, emitted = run_stream(chunks)
    assert emitted == state.text
    assert state.text == "Intro " + THINK_OPEN + "reasoning" + THINK_CLOSE + " answer score <"


def test_character_by_character_stream_repairs_unclosed_nested_tags() -> None:
    # Balanced text needs no repair, so it cannot show that a tag split across
    # single-character chunks is still recognised. Stream an unclosed, nested
    # example instead: only the split-tag handling makes the two paths agree.
    whole = "Intro " + THINK_OPEN + "reasoning " + THINK_OPEN + "nested"
    state, emitted = run_stream(list(whole))
    assert emitted == state.text
    assert state.text == close_unclosed_think_tags(whole)
    assert state.text.count(THINK_CLOSE) == 2
