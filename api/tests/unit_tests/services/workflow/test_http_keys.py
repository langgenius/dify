import pytest

from services.workflow.http_keys import (
    key_place,
    needs_key,
    secret_headers,
    typed_key,
    with_blank_key,
    without_saved_key,
    without_typed_key,
)
from services.workflow.kept_values import keep_hidden


def _call(key: str | None = "typed", **changes: object) -> dict[str, object]:
    config = {"type": "bearer", **({} if key is None else {"api_key": key})}
    authorization = {"type": "api-key", "config": config}
    return {"type": "http-request", "url": "https://api.example.com/v1", "authorization": authorization, **changes}


@pytest.mark.parametrize("url", ["https://API.example.com:443/v2", "HTTPS://api.example.com?x=1"])
def test_a_key_stays_with_its_origin(url: str) -> None:
    assert key_place(_call(url=url)) == key_place(_call())


@pytest.mark.parametrize(
    "url",
    [
        "http://api.example.com/v1",
        "https://api.example.com:8443/v1",
        "https://api.example.com.evil.test/v1",
        "https://api.example.com@evil.test/v1",
        "https://api.example.com\\@evil.test/v1",
        "{{#start.url#}}",
        "",
    ],
)
def test_a_key_leaves_with_another_address(url: str) -> None:
    sent = without_typed_key(_call(url=url))

    kept = keep_hidden({"data": _call()}, {"data": without_typed_key(_call())}, {"data": sent})

    assert key_place(_call(url=url)) != key_place(_call())
    assert kept == {"data": sent}


def test_a_blank_key_at_the_same_place_is_put_back() -> None:
    sent = without_typed_key(_call(url="https://api.example.com/v2"))

    kept = keep_hidden({"data": _call()}, {"data": without_typed_key(_call())}, {"data": sent})

    assert kept == {"data": _call(url="https://api.example.com/v2")}


def test_a_key_that_names_a_variable_is_shown() -> None:
    named = _call("{{#env.KEY#}}")

    assert typed_key(named) is None
    assert without_typed_key(named) == named


def test_a_key_left_out_is_blank() -> None:
    assert with_blank_key(_call(None)) == _call("")
    assert needs_key(_call(None))
    assert not needs_key(_call())


@pytest.mark.parametrize("authorization", [None, [], "x", {}, {"type": "no-auth", "config": None}, {"config": 1}])
def test_an_odd_or_absent_sign_in_has_no_key(authorization: object) -> None:
    data = _call(authorization=authorization)

    assert (typed_key(data), key_place(data), needs_key(data)) == (None, (), False)
    assert without_typed_key(data) == with_blank_key(data) == data


@pytest.mark.parametrize("headers", [None, 3, "", "X-Token", "X-Token:", "Authorization: Bearer {{#env.K#}}"])
def test_headers_without_a_typed_credential_are_quiet(headers: object) -> None:
    assert secret_headers(_call(headers=headers)) == []


def test_a_typed_credential_is_named_by_its_header_only() -> None:
    assert secret_headers(_call(headers="Accept: a\nX-Api-Key: typed\nAuthorization: Basic abc")) == [
        "X-Api-Key",
        "Authorization",
    ]


def test_writing_the_saved_key_is_no_edit_even_when_the_address_is_left_out() -> None:
    shown, saved = without_typed_key(_call()), typed_key(_call())
    sent = {"authorization": _call()["authorization"]}

    assert without_saved_key(sent, saved, shown=shown) == {"authorization": shown["authorization"]}
    assert without_saved_key({**sent, "url": "https://x"}, saved, shown=shown) == {**sent, "url": "https://x"}
    assert without_saved_key({"title": "New"}, saved, shown=shown) == {"title": "New"}
