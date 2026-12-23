import re
from collections.abc import Mapping

import pytest

from core.moderation.base import ModerationAction, ModerationInputsResult, ModerationOutputsResult
from core.moderation.keywords.keywords import KeywordsModeration

type DirectionConfig = dict[str, bool | str]
type KeywordsConfig = dict[str, str | DirectionConfig]

INPUTS_ON: DirectionConfig = {"enabled": True, "preset_response": "Input blocked"}
OUTPUTS_ON: DirectionConfig = {"enabled": True, "preset_response": "Output blocked"}
OFF: DirectionConfig = {"enabled": False}

# Integers, floats and booleans are accepted where complex is expected.
type InputValue = (
    complex | bytes | list[str] | tuple[str, ...] | set[str] | dict[str, str] | dict[str, dict[str, str]] | None
)


def _config(
    keywords: str = "badword",
    *,
    inputs_config: DirectionConfig = INPUTS_ON,
    outputs_config: DirectionConfig = OUTPUTS_ON,
) -> KeywordsConfig:
    return {"inputs_config": inputs_config, "outputs_config": outputs_config, "keywords": keywords}


def _moderation(config: KeywordsConfig | None) -> KeywordsModeration:
    return KeywordsModeration(app_id="app", tenant_id="tenant", config=config)


def _inputs_result(flagged: bool, preset_response: str = "Input blocked") -> ModerationInputsResult:
    return ModerationInputsResult(
        flagged=flagged, action=ModerationAction.DIRECT_OUTPUT, preset_response=preset_response, inputs={}, query=""
    )


def _outputs_result(flagged: bool, preset_response: str = "Output blocked") -> ModerationOutputsResult:
    return ModerationOutputsResult(
        flagged=flagged, action=ModerationAction.DIRECT_OUTPUT, preset_response=preset_response, text=""
    )


def _check_inputs(keywords: str, inputs: Mapping[str, str | InputValue], flagged: bool, query: str = "") -> None:
    """Check inputs on new instances, with the outputs direction enabled and disabled."""
    for outputs_config in (OUTPUTS_ON, OFF):
        moderation = _moderation(_config(keywords, outputs_config=outputs_config))
        assert moderation.moderation_for_inputs(dict(inputs), query) == _inputs_result(flagged)


def _check_outputs(keywords: str, text: str, flagged: bool) -> None:
    """Check an output on new instances, with the inputs direction enabled and disabled."""
    for inputs_config in (INPUTS_ON, OFF):
        moderation = _moderation(_config(keywords, inputs_config=inputs_config))
        assert moderation.moderation_for_outputs(text) == _outputs_result(flagged)


def _check_texts_in_a_row(keywords: str, texts: list[tuple[str, bool]]) -> None:
    """Check texts one after another on one instance: through each method alone, then through all of them in turn."""
    config = _config(keywords)

    moderation = _moderation(config)
    for text, flagged in texts:
        assert moderation.moderation_for_inputs({"text": text}) == _inputs_result(flagged)

    moderation = _moderation(config)
    for text, flagged in texts:
        assert moderation.moderation_for_inputs({}, query=text) == _inputs_result(flagged)

    moderation = _moderation(config)
    for text, flagged in texts:
        assert moderation.moderation_for_outputs(text) == _outputs_result(flagged)

    moderation = _moderation(config)
    for text, flagged in texts:
        assert moderation.moderation_for_inputs({"text": text}) == _inputs_result(flagged)
        assert moderation.moderation_for_inputs({}, query=text) == _inputs_result(flagged)
        assert moderation.moderation_for_outputs(text) == _outputs_result(flagged)


class TestValidateConfig:
    @pytest.mark.parametrize(
        "config",
        [
            pytest.param(_config(), id="both-enabled"),
            pytest.param(_config(outputs_config=OFF), id="only-inputs-enabled"),
            pytest.param(_config(inputs_config=OFF), id="only-outputs-enabled"),
            pytest.param(_config("x" * 10000), id="10000-characters"),
            pytest.param(_config("\n".join(f"word{i}" for i in range(100))), id="100-rows"),
            # Regression: blank rows used to count towards the row limit.
            pytest.param(_config("\n".join(f"word{i}" for i in range(100)) + "\n"), id="100-rows-and-trailing-newline"),
            pytest.param(
                _config("\n".join(f"word{i}" for i in range(100)) + "\n", outputs_config=OFF),
                id="100-rows-and-trailing-newline-with-only-inputs-enabled",
            ),
            pytest.param(_config("\n \r\n".join(f"word{i}" for i in range(100))), id="100-rows-and-blank-rows-between"),
            pytest.param(
                _config(
                    inputs_config={"enabled": True, "preset_response": "x" * 100},
                    outputs_config={"enabled": True, "preset_response": "x" * 100},
                ),
                id="100-character-preset-responses",
            ),
            pytest.param(
                _config(inputs_config={"enabled": True, "preset_response": "x" * 100}, outputs_config=OFF),
                id="100-character-preset-response-with-only-inputs-enabled",
            ),
            pytest.param(
                _config(inputs_config=OFF, outputs_config={"enabled": True, "preset_response": "x" * 100}),
                id="100-character-preset-response-with-only-outputs-enabled",
            ),
        ],
    )
    def test_accepts(self, config: KeywordsConfig) -> None:
        KeywordsModeration.validate_config("tenant", config)

    @pytest.mark.parametrize(
        ("config", "message"),
        [
            pytest.param(
                {"inputs_config": INPUTS_ON, "outputs_config": OUTPUTS_ON}, "keywords is required", id="no-keywords"
            ),
            pytest.param(_config(""), "keywords is required", id="empty-keywords"),
            pytest.param(_config("x" * 10001), "keywords length must be less than 10000", id="10001-characters"),
            pytest.param(
                _config("\n".join(f"word{i}" for i in range(101))),
                "the number of rows for the keywords must be less than 100",
                id="101-rows",
            ),
            pytest.param(
                {"outputs_config": OUTPUTS_ON, "keywords": "badword"},
                "inputs_config must be a dict",
                id="no-inputs-config",
            ),
            pytest.param(
                {"inputs_config": INPUTS_ON, "keywords": "badword"},
                "outputs_config must be a dict",
                id="no-outputs-config",
            ),
            pytest.param(
                _config(inputs_config=OFF, outputs_config=OFF),
                "At least one of inputs_config or outputs_config must be enabled",
                id="both-disabled",
            ),
            pytest.param(
                _config(inputs_config={"enabled": True}),
                "inputs_config.preset_response is required",
                id="no-inputs-preset-response",
            ),
            pytest.param(
                _config(inputs_config={"enabled": True}, outputs_config=OFF),
                "inputs_config.preset_response is required",
                id="no-preset-response-with-only-inputs-enabled",
            ),
            pytest.param(
                _config(outputs_config={"enabled": True}),
                "outputs_config.preset_response is required",
                id="no-outputs-preset-response",
            ),
            pytest.param(
                _config(inputs_config=OFF, outputs_config={"enabled": True}),
                "outputs_config.preset_response is required",
                id="no-preset-response-with-only-outputs-enabled",
            ),
            pytest.param(
                _config(inputs_config={"enabled": True, "preset_response": "x" * 101}),
                "inputs_config.preset_response must be less than 100 characters",
                id="101-character-inputs-preset-response",
            ),
            pytest.param(
                _config(inputs_config={"enabled": True, "preset_response": "x" * 101}, outputs_config=OFF),
                "inputs_config.preset_response must be less than 100 characters",
                id="101-character-preset-response-with-only-inputs-enabled",
            ),
            pytest.param(
                _config(outputs_config={"enabled": True, "preset_response": "x" * 101}),
                "outputs_config.preset_response must be less than 100 characters",
                id="101-character-outputs-preset-response",
            ),
            pytest.param(
                _config(inputs_config=OFF, outputs_config={"enabled": True, "preset_response": "x" * 101}),
                "outputs_config.preset_response must be less than 100 characters",
                id="101-character-preset-response-with-only-outputs-enabled",
            ),
        ],
    )
    def test_rejects(self, config: KeywordsConfig, message: str) -> None:
        with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
            KeywordsModeration.validate_config("tenant", config)


@pytest.mark.parametrize(
    ("keywords", "text", "flagged"),
    [
        # Any row matches, anywhere in the text, also inside a longer word.
        pytest.param("first\nsecond\nthird", "first of all", True, id="first-row-at-start"),
        pytest.param("first\nsecond\nthird", "a split-second choice", True, id="middle-row-after-hyphen"),
        pytest.param("first\nsecond\nthird", "this is the third", True, id="last-row-at-end"),
        pytest.param("first\nsecond\nthird", "clean text", False, id="no-row"),
        pytest.param("first\nsecond\nthird", "the third comes after the first", True, id="two-rows"),
        pytest.param("bad\nbadword", "badword", True, id="overlapping-rows"),
        pytest.param("bad", "this is badass", True, id="start-of-longer-word"),
        pytest.param("bad", "this is notbad", True, id="end-of-longer-word"),
        pytest.param("bad", "bad things are bad and bad", True, id="repeated"),
        pytest.param("bad", "b-a-d b ad", False, id="separated-letters"),
        pytest.param("badword", "", False, id="empty-text"),
        pytest.param("badword", "line 1\nbadword\nline 3", True, id="multiline-text"),
        pytest.param("badword", "clean " * 2000 + "badword", True, id="end-of-long-text"),
        pytest.param("badword", "clean " * 2000, False, id="clean-long-text"),
        pytest.param("a" * 1000, "this has " + "a" * 1000 + " in it", True, id="long-keyword"),
        pytest.param("a", "This has an a", True, id="single-letter"),
        pytest.param("\n".join(f"<{i}>" for i in range(100)), "row <0>", True, id="first-of-100-rows"),
        pytest.param("\n".join(f"<{i}>" for i in range(100)), "row <50>", True, id="middle-of-100-rows"),
        pytest.param("\n".join(f"<{i}>" for i in range(100)), "row <99>", True, id="last-of-100-rows"),
        pytest.param("\n".join(f"<{i}>" for i in range(100)), "row <100>", False, id="none-of-100-rows"),
        # Case is ignored on both sides, beyond ASCII too.
        pytest.param("badword", "a BADWORD here", True, id="uppercase-text"),
        pytest.param("BADWORD", "a badword here", True, id="uppercase-keyword"),
        pytest.param("BaDwOrD", "a bAdWoRd here", True, id="mixed-case"),
        pytest.param("Bad-Word", "a BAD-WORD here", True, id="case-with-hyphen"),
        pytest.param("café", "Welcome to CAFÉ", True, id="uppercase-accented-text"),
        pytest.param("café\nnaïve\nrésumé", "Don't be naïve", True, id="accented"),
        pytest.param("ЗАПРЕЩЕНО", "Это запрещено", True, id="uppercase-cyrillic-keyword"),
        # Scripts without case or word separators.
        pytest.param("敏感词\n违禁词", "这是一个违禁词测试", True, id="chinese"),
        pytest.param("敏感词\n违禁词", "这是一个测试", False, id="chinese-clean"),
        pytest.param("禁止\nきんし\nキンシ", "これは禁止です", True, id="japanese-kanji"),
        pytest.param("禁止\nきんし\nキンシ", "これはきんしです", True, id="japanese-hiragana"),
        pytest.param("禁止\nきんし\nキンシ", "これはキンシです", True, id="japanese-katakana"),
        pytest.param("محظور", "هذا محظور في النظام", True, id="arabic"),
        pytest.param("🚫", "This is 🚫 prohibited", True, id="emoji"),
        pytest.param("prohibited", "This is 🚫 prohibited", True, id="word-after-emoji"),
        pytest.param("bad\n坏\nплохо\nmal", "这很坏", True, id="mixed-languages"),
        # Pattern characters are literal. See also the pairs in the next test.
        pytest.param("(bad", "an unbalanced (bad here", True, id="invalid-regex"),
        pytest.param("http://\nwww.", "Visit http://example.com", True, id="url"),
        pytest.param("<script>\n<?php", "<script>alert('xss')</script>", True, id="markup"),
        # Whitespace inside a row is part of the keyword.
        pytest.param("bad\tword", "a bad\tword here", True, id="inner-tab"),
        # Regression: whitespace around a row is ignored.
        pytest.param("spam\r\nfree money", "this is spam", True, id="crlf-rows"),
        pytest.param(" \tbadword  ", "a:badword.", True, id="surrounding-whitespace"),
        pytest.param("\n\n   \n", "some   clean text", False, id="only-blank-rows"),
    ],
)
def test_keyword_matching(keywords: str, text: str, flagged: bool) -> None:
    _check_inputs(keywords, {"text": text}, flagged)
    _check_inputs(keywords, {}, flagged, query=text)
    _check_outputs(keywords, text, flagged)


@pytest.mark.parametrize(
    ("keywords", "matching", "clean"),
    [
        pytest.param("bad.*word", "a bad.*word here", "a bad other word", id="regex"),
        pytest.param("bad.word", "a bad.word here", "a badXword here", id="dot"),
        pytest.param("bad*word", "a bad*word here", "a badXword here", id="asterisk"),
        pytest.param("bad?word", "a bad?word here", "a badXword here", id="question-mark"),
        pytest.param("bad word", "a bad word here", "a bad and a word", id="inner-space"),
        pytest.param("bad\rword", "a bad\rword here", "a bad and a word", id="inner-carriage-return"),
    ],
)
def test_one_instance_checks_each_text_anew(keywords: str, matching: str, clean: str) -> None:
    _check_texts_in_a_row(keywords, [(matching, True), (clean, False), (matching, True)])


@pytest.mark.parametrize(
    ("keywords", "matching", "clean"),
    [
        # Regression: a blank row drops neither the rows before it nor the rows after it.
        pytest.param(
            "badword\n\n   \n\t\r\nworse", ("a badword here", "even worse"), "some   clean\t\r\ntext", id="blank-rows"
        ),
        pytest.param(
            "bad\n坏\nплохо\nmal", ("a bad day", "这很坏", "это плохо", "muy mal"), "clean", id="mixed-languages"
        ),
    ],
)
def test_one_instance_matches_every_keyword(keywords: str, matching: tuple[str, ...], clean: str) -> None:
    moderation = _moderation(_config(keywords))

    # The first output call sees another keyword than the input call before it.
    assert moderation.moderation_for_inputs({"text": matching[0]}) == _inputs_result(True)
    assert moderation.moderation_for_outputs(matching[1]) == _outputs_result(True)
    _check_texts_in_a_row(keywords, [*((text, True) for text in matching), (clean, False)])


@pytest.mark.parametrize(
    ("inputs_response", "outputs_response"),
    [("Input contains sensitive words", "Output contains sensitive words"), ("Blocked", "Blocked")],
)
def test_configured_preset_responses_are_returned(inputs_response: str, outputs_response: str) -> None:
    config = _config(
        inputs_config={"enabled": True, "preset_response": inputs_response},
        outputs_config={"enabled": True, "preset_response": outputs_response},
    )
    inputs_moderation, outputs_moderation = _moderation(config), _moderation(config)

    for text, flagged in (("a badword here", True), ("clean", False)):
        assert inputs_moderation.moderation_for_inputs({"text": text}) == _inputs_result(flagged, inputs_response)
        assert outputs_moderation.moderation_for_outputs(text) == _outputs_result(flagged, outputs_response)


@pytest.mark.parametrize(
    ("inputs", "query", "flagged"),
    [
        pytest.param({"a": "badword", "b": "clean", "c": "clean"}, "", True, id="first-field"),
        pytest.param({"a": "clean", "b": "badword", "c": "clean"}, "", True, id="middle-field"),
        pytest.param({"a": "clean", "b": "clean", "c": "badword"}, "", True, id="last-field"),
        pytest.param({"a": "badword", "b": "badword", "c": "clean"}, "", True, id="two-fields"),
        pytest.param({"a": "badword"}, "badword", True, id="field-and-query"),
        pytest.param({"a": "clean"}, "badword", True, id="only-query"),
        pytest.param({"a": "badword"}, "clean", True, id="clean-query-does-not-hide-field"),
        pytest.param({"a": "clean", "b": "clean"}, "clean", False, id="all-clean"),
        pytest.param({}, "", False, id="nothing-to-check"),
    ],
)
def test_inputs_check_every_field_and_the_query(inputs: dict[str, str], query: str, flagged: bool) -> None:
    _check_inputs("badword", inputs, flagged, query)


@pytest.mark.parametrize(
    ("keyword", "value", "flagged"),
    [
        pytest.param("234", 12345, True, id="integer"),
        pytest.param("-100", -100, True, id="negative-integer"),
        pytest.param("2.5", 12.55, True, id="float"),
        pytest.param("true", True, True, id="boolean"),
        pytest.param("none", None, True, id="none"),
        # str(1e10) is "10000000000.0".
        pytest.param("10000000000", 1e10, True, id="large-float"),
        pytest.param("1e+10", 1e10, False, id="large-float-is-not-in-scientific-notation"),
        pytest.param("badword", ["BADWORD", "good", "clean"], True, id="list-first-item"),
        pytest.param("badword", ["good", "BADWORD", "clean"], True, id="list-middle-item"),
        pytest.param("badword", ["good", "BADWORD"], True, id="list-last-item"),
        pytest.param("badword", ("good", "badword", "clean"), True, id="tuple-middle-item"),
        pytest.param("badword", ("good", "badword"), True, id="tuple-last-item"),
        pytest.param("badword", {"good", "badword"}, True, id="set"),
        pytest.param("badword", b"badword", True, id="bytes"),
        pytest.param("badword", {"inner": "badword"}, True, id="dict"),
        pytest.param("badword", {"outer": {"inner": "a badword"}}, True, id="nested-dict"),
        pytest.param("badword", 12345, False, id="clean-integer"),
        pytest.param("badword", None, False, id="clean-none"),
        pytest.param("badword", float("inf"), False, id="infinity"),
        pytest.param("badword", float("-inf"), False, id="negative-infinity"),
        pytest.param("badword", complex(1, 2), False, id="complex"),
        pytest.param("badword", [], False, id="empty-list"),
        pytest.param("badword", ["good"], False, id="clean-list"),
        pytest.param("badword", {}, False, id="empty-dict"),
    ],
)
def test_non_string_input_values_are_checked_as_text(keyword: str, value: InputValue, flagged: bool) -> None:
    _check_inputs(keyword, {"value": value}, flagged)


# A leftover preset response must not leak from a disabled direction, and a missing one must not break it.
@pytest.mark.parametrize(
    "disabled", [OFF, {"enabled": False, "preset_response": "Leftover"}], ids=["no-preset", "leftover-preset"]
)
class TestDisabledDirection:
    def test_inputs_disabled(self, disabled: DirectionConfig) -> None:
        for outputs_first in (False, True):
            moderation = _moderation(_config(inputs_config=disabled))

            if outputs_first:
                assert moderation.moderation_for_outputs("badword") == _outputs_result(True)
            assert moderation.moderation_for_inputs({"text": "badword"}, "badword") == ModerationInputsResult(
                flagged=False, action=ModerationAction.DIRECT_OUTPUT, preset_response=""
            )
            assert moderation.moderation_for_outputs("badword") == _outputs_result(True)

    def test_outputs_disabled(self, disabled: DirectionConfig) -> None:
        for inputs_first in (False, True):
            moderation = _moderation(_config(outputs_config=disabled))

            if inputs_first:
                assert moderation.moderation_for_inputs({"text": "badword"}) == _inputs_result(True)
            assert moderation.moderation_for_outputs("badword") == ModerationOutputsResult(
                flagged=False, action=ModerationAction.DIRECT_OUTPUT, preset_response=""
            )
            assert moderation.moderation_for_inputs({"text": "badword"}) == _inputs_result(True)

    def test_both_disabled(self, disabled: DirectionConfig) -> None:
        config = _config(inputs_config=disabled, outputs_config=disabled)

        assert _moderation(config).moderation_for_inputs({"text": "badword"}, "badword") == ModerationInputsResult(
            flagged=False, action=ModerationAction.DIRECT_OUTPUT, preset_response=""
        )
        assert _moderation(config).moderation_for_outputs("badword") == ModerationOutputsResult(
            flagged=False, action=ModerationAction.DIRECT_OUTPUT, preset_response=""
        )


class TestUnusableConfig:
    """A broken config must raise instead of letting content through unchecked."""

    def test_config_not_set(self) -> None:
        with pytest.raises(ValueError, match=r"^The config is not set\.$"):
            _moderation(None).moderation_for_inputs({"text": "badword"})
        with pytest.raises(ValueError, match=r"^The config is not set\.$"):
            _moderation(None).moderation_for_outputs("badword")

    def test_direction_missing(self) -> None:
        with pytest.raises(KeyError, match="inputs_config"):
            _moderation({"outputs_config": OUTPUTS_ON, "keywords": "badword"}).moderation_for_inputs(
                {"text": "badword"}
            )
        with pytest.raises(KeyError, match="outputs_config"):
            _moderation({"inputs_config": INPUTS_ON, "keywords": "badword"}).moderation_for_outputs("badword")

    @pytest.mark.parametrize("other_direction", [{"enabled": True, "preset_response": "Blocked"}, OFF])
    def test_keywords_missing(self, other_direction: DirectionConfig) -> None:
        with pytest.raises(KeyError, match="keywords"):
            _moderation({"inputs_config": INPUTS_ON, "outputs_config": other_direction}).moderation_for_inputs(
                {"text": "badword"}
            )
        with pytest.raises(KeyError, match="keywords"):
            _moderation({"inputs_config": other_direction, "outputs_config": OUTPUTS_ON}).moderation_for_outputs(
                "badword"
            )

    def test_config_is_not_a_dict(self) -> None:
        moderation = KeywordsModeration(
            app_id="app",
            tenant_id="tenant",
            config="invalid",  # pyrefly: ignore[bad-argument-type]
        )

        with pytest.raises(TypeError):
            moderation.moderation_for_inputs({"text": "badword"})
