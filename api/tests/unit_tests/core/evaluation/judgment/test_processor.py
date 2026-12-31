"""Tests for evaluation judgment conditions."""

import decimal

import pytest

from core.evaluation.entities.judgment_entity import JudgmentCondition, JudgmentConfig, JudgmentResult
from core.evaluation.judgment import processor
from core.evaluation.judgment.processor import JudgmentProcessor


def test_evaluate_combines_node_scoped_metrics_with_and() -> None:
    config = JudgmentConfig(
        logical_operator="and",
        conditions=[
            JudgmentCondition(
                variable_selector=["llm-1", "faithfulness"],
                comparison_operator=">",
                value="0.8",
            ),
            JudgmentCondition(
                variable_selector=["retrieval-1", "context_precision"],
                comparison_operator=">=",
                value="0.7",
            ),
        ],
    )

    result = JudgmentProcessor.evaluate(
        {
            ("llm-1", "faithfulness"): 0.9,
            ("retrieval-1", "context_precision"): 0.75,
        },
        config,
    )

    assert result.passed is True
    assert [condition.passed for condition in result.condition_results] == [True, True]
    assert config.conditions[1].comparison_operator == "≥"


def test_evaluate_reports_missing_metric() -> None:
    config = JudgmentConfig(
        conditions=[
            JudgmentCondition(
                variable_selector=["llm-1", "faithfulness"],
                comparison_operator=">",
                value="0.8",
            )
        ]
    )

    result = JudgmentProcessor.evaluate({}, config)

    assert result.passed is False
    assert result.condition_results[0].error == (
        "Metric 'faithfulness' on node 'llm-1' not found in evaluation results"
    )


def test_evaluate_supports_workflow_string_operators() -> None:
    config = JudgmentConfig(
        logical_operator="or",
        conditions=[
            JudgmentCondition(
                variable_selector=["custom-evaluator", "label"],
                comparison_operator="contains",
                value="accepted",
            )
        ],
    )

    result = JudgmentProcessor.evaluate(
        {("custom-evaluator", "label"): "evaluation-accepted"},
        config,
    )

    assert result.passed is True


def _evaluate_score(metric_value: int | float | bool | str, operator: str, threshold: str) -> JudgmentResult:
    config = JudgmentConfig(
        conditions=[
            JudgmentCondition(
                variable_selector=["custom-evaluator", "score"],
                comparison_operator=operator,
                value=threshold,
            )
        ]
    )
    return JudgmentProcessor.evaluate({("custom-evaluator", "score"): metric_value}, config)


@pytest.mark.parametrize(
    ("metric_value", "operator", "threshold", "expected_passed"),
    [
        pytest.param(3, "≠", "3.5", True, id="int-not-equal-decimal"),
        pytest.param(3, "=", "3.5", False, id="int-equal-decimal"),
        pytest.param(1, "=", "1.0", True, id="int-equal-integral-decimal"),
        pytest.param(1000, "=", "1e3", True, id="int-equal-exponent"),
        pytest.param(3, "=", " +3.0 ", True, id="int-equal-padded-signed-decimal"),
        pytest.param(1000, "≠", "1_000.5", True, id="int-not-equal-underscored-decimal"),
        pytest.param(3, "=", "\u0663.0", True, id="int-equal-unicode-digit-decimal"),
        pytest.param(0, "=", "1e-1000", False, id="int-equal-tiny-decimal-no-underflow"),
        pytest.param(0, "≠", "1e-1000", True, id="int-not-equal-tiny-decimal-no-underflow"),
        pytest.param(2**53 + 1, "=", "9007199254740992.0", False, id="large-int-equal-decimal-exact"),
        pytest.param(2**53 + 1, "=", "9007199254740993.0", True, id="large-int-equal-same-decimal"),
        pytest.param(3, "=", "3", True, id="int-equal-integer"),
        pytest.param(2**53 + 1, "≠", str(2**53), True, id="large-int-not-equal-integer-literal"),
        pytest.param(2**53 + 1, "=", str(2**53 + 1), True, id="large-int-equal-integer-literal"),
        pytest.param(3, ">", "2.5", True, id="int-greater-than-decimal"),
        pytest.param(3, "<", "3.5", True, id="int-less-than-decimal"),
        # Ordering operators stay on the workflow engine, matching its existing results.
        pytest.param(2**53 + 1, "≤", "9007199254740992.5", False, id="large-int-less-equal-decimal"),
        pytest.param(2**53 + 1, ">", "9007199254740992.0", True, id="large-int-greater-than-decimal"),
        pytest.param(0.85, "=", "0.85", True, id="float-equal-decimal"),
        pytest.param(3.0, "=", "3", True, id="float-equal-integer"),
        pytest.param(0.85, "≥", "0.9", False, id="float-below-threshold"),
        pytest.param(True, "=", "1", True, id="bool-metric"),
        pytest.param("0.9", "≥", "0.8", True, id="numeric-string-metric"),
        pytest.param("3", "=", "3.5", False, id="numeric-string-metric-equal-decimal"),
    ],
)
def test_numeric_operators_compare_metric_values_numerically(
    metric_value: int | float | bool | str,
    operator: str,
    threshold: str,
    expected_passed: bool,
) -> None:
    result = _evaluate_score(metric_value, operator, threshold)

    assert result.condition_results[0].error is None
    assert result.passed is expected_passed
    assert result.condition_results[0].actual_value == metric_value


@pytest.mark.parametrize(
    ("operator", "threshold"),
    [
        pytest.param("=", "abc", id="equal-non-numeric"),
        pytest.param("≠", "nan", id="not-equal-nan"),
        pytest.param("=", "Infinity", id="equal-infinity"),
        pytest.param(">", "abc", id="greater-than-non-numeric"),
        pytest.param("=", "1e400", id="equal-float-overflow"),
        pytest.param("≠", "0x10", id="not-equal-hex"),
        pytest.param("≠", "__3.5__", id="not-equal-wrapped-underscores"),
        pytest.param("=", "__3.5__", id="equal-wrapped-underscores"),
        pytest.param("≠", "3__5", id="not-equal-double-underscore"),
        pytest.param("=", "3__5", id="equal-double-underscore"),
        pytest.param("≠", "_3.5", id="not-equal-leading-underscore"),
        pytest.param("=", "_3.5", id="equal-leading-underscore"),
    ],
)
def test_int_metric_with_invalid_threshold_fails_condition(operator: str, threshold: str) -> None:
    with decimal.localcontext() as context:
        context.clear_flags()
        result = _evaluate_score(3, operator, threshold)

        assert not context.flags[decimal.InvalidOperation]
    assert result.passed is False
    assert (result.condition_results[0].error or "").startswith("EVAL_JUDGMENT_FAILED:")


def test_malformed_threshold_does_not_pass_or_condition() -> None:
    config = JudgmentConfig(
        logical_operator="or",
        conditions=[
            JudgmentCondition(
                variable_selector=["custom-evaluator", "score"], comparison_operator="≠", value="__3.5__"
            ),
            JudgmentCondition(variable_selector=["custom-evaluator", "score"], comparison_operator="=", value="4"),
        ],
    )

    result = JudgmentProcessor.evaluate({("custom-evaluator", "score"): 3}, config)

    assert result.passed is False
    assert [condition.passed for condition in result.condition_results] == [False, False]
    assert (result.condition_results[0].error or "").startswith("EVAL_JUDGMENT_FAILED:")
    assert result.condition_results[1].error is None


def test_empty_conditions_pass_without_metric_lookup() -> None:
    result = JudgmentProcessor.evaluate({}, JudgmentConfig(logical_operator="and", conditions=[]))

    assert result.passed is True
    assert result.condition_results == []


def test_failed_and_condition_stops_before_following_metric() -> None:
    config = JudgmentConfig(
        logical_operator="and",
        conditions=[
            JudgmentCondition(variable_selector=["llm-1", "faithfulness"], comparison_operator=">", value="0.8"),
            JudgmentCondition(variable_selector=["llm-2", "answer_relevancy"], comparison_operator=">", value="0.8"),
        ],
    )

    result = JudgmentProcessor.evaluate({("llm-1", "faithfulness"): 0.5}, config)

    assert result.passed is False
    assert len(result.condition_results) == 1


def test_short_selector_returns_condition_error() -> None:
    config = JudgmentConfig(
        conditions=[JudgmentCondition(variable_selector=["llm-1"], comparison_operator=">", value="0.8")]
    )

    result = JudgmentProcessor.evaluate({}, config)

    assert result.passed is False
    assert "at least 2 elements" in (result.condition_results[0].error or "")


def test_invalid_comparison_becomes_a_condition_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_comparison(**_kwargs: object) -> bool:
        raise ValueError("invalid numeric comparison")

    monkeypatch.setattr(processor, "_evaluate_condition", fail_comparison)
    config = JudgmentConfig(
        conditions=[
            JudgmentCondition(variable_selector=["llm-1", "faithfulness"], comparison_operator=">", value="0.8")
        ]
    )

    result = JudgmentProcessor.evaluate({("llm-1", "faithfulness"): 0.9}, config)

    assert result.passed is False
    assert result.condition_results[0].error is not None
    assert result.condition_results[0].error.startswith("EVAL_JUDGMENT_FAILED:")
    assert "invalid numeric comparison" not in result.condition_results[0].error
