import pytest

from services.rag_pipeline.datasource_parameters import datasource_variable_names, resolve_datasource_parameters


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("{{#input_check.url#}}", "url"),
        ("{{#input-check.config.url#}}", "url"),
        (["input-check", "url"], "url"),
        ("{{#input-check.123#}}", "123"),
        ("{{#input-check.url#}}/suffix", "url"),
        ("prefix/{{#input-check.url#}}", "url"),
        ("https://example.com", None),
        (None, None),
        ("", None),
        ([], None),
        ({}, None),
        (False, None),
        (0, None),
    ],
)
def test_input_binding_preserves_datasource_selector_contract(value: object, expected: str | None) -> None:
    parameters = {"input": {"value": value}}
    assert datasource_variable_names(parameters) == ({expected} if expected is not None else set())
    assert resolve_datasource_parameters(parameters, {}) == {"input": value}
