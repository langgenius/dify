import pytest

from domain.rag_pipeline.datasource_parameters import get_input_variable_name


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("{{#input_check.url#}}", "url"),
        ("{{#input-check.config.url#}}", "url"),
        (["input-check", "url"], "url"),
        ("{{#input-check.123#}}", "123"),
        ("{{#input-check.url#}}/suffix", "url"),
        ("prefix/{{#input-check.url#}}", None),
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
    assert get_input_variable_name(value) == expected
