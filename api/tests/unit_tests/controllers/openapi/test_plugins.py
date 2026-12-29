import httpx
import pytest

from configs import dify_config
from controllers.openapi._errors import MarketplaceUnavailable
from controllers.openapi.plugins import _plugin_errors, missing_plugin_hints
from controllers.openapi.tool_providers import SUGGESTION_TIMEOUT


def test_marketplace_network_failure_is_marketplace_unavailable() -> None:
    with pytest.raises(MarketplaceUnavailable):
        with _plugin_errors():
            raise httpx.ConnectError("marketplace unreachable")


def _listed(plugin_id: str, status: str = "active") -> dict[str, object]:
    org, _, name = plugin_id.partition("/")
    text = {"en_US": name}
    return {
        "name": name,
        "org": org,
        "plugin_id": plugin_id,
        "icon": "icon.svg",
        "label": text,
        "brief": text,
        "resource": {"memory": 1},
        "latest_version": "1.0.0",
        "latest_package_identifier": f"{plugin_id}:1.0.0@abc",
        "status": status,
        "deprecated_reason": "",
        "alternative_plugin_id": "",
    }


def _marketplace(monkeypatch: pytest.MonkeyPatch, answer: httpx.Response | httpx.HTTPError) -> list[object]:
    asked: list[object] = []

    def post(url: str, *, json: dict[str, object], headers: dict[str, str], timeout: float) -> httpx.Response:
        assert url.endswith("/api/v1/plugins/batch")
        assert headers
        assert timeout == SUGGESTION_TIMEOUT
        asked.append(json["plugin_ids"])
        if isinstance(answer, httpx.HTTPError):
            raise answer
        return answer

    monkeypatch.setattr(dify_config, "MARKETPLACE_ENABLED", True)
    monkeypatch.setattr("core.helper.marketplace.httpx.post", post)
    return asked


def _answer(*plugins: dict[str, object]) -> httpx.Response:
    return httpx.Response(200, json={"data": {"plugins": plugins}}, request=httpx.Request("POST", "https://m.test"))


def test_a_missing_plugin_comes_with_the_way_to_install_it(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = _marketplace(
        monkeypatch, _answer(_listed("acme/search"), _listed("acme/gone", status="deleted"), _listed("acme/unasked"))
    )

    [hint] = missing_plugin_hints("workspace-1", ("acme/gone", "acme/private", "acme/search"))

    assert asked == [["acme/gone", "acme/private", "acme/search"]]
    assert (hint.op, hint.input) == (
        "install.plugin",
        {"workspace_id": "workspace-1", "identifiers": ["acme/search:1.0.0@abc"]},
    )
    assert "acme/gone" not in hint.summary


_UNUSABLE_ANSWERS: list[object] = [{}, {"data": None}, {"data": {"plugins": None}}, "text"]


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param(httpx.ConnectError("down"), id="unreachable"),
        *(
            pytest.param(httpx.Response(200, json=body, request=httpx.Request("POST", "https://m.test")), id=str(body))
            for body in _UNUSABLE_ANSWERS
        ),
    ],
)
def test_a_marketplace_that_does_not_answer_leaves_the_search_to_run_later(
    monkeypatch: pytest.MonkeyPatch, answer: httpx.Response | httpx.HTTPError
) -> None:
    _marketplace(monkeypatch, answer)

    [hint] = missing_plugin_hints("workspace-1", ("acme/search",))

    assert (hint.op, hint.input) == ("get.marketplace.plugin", {"workspace_id": "workspace-1", "query": "search"})


def test_nothing_is_asked_without_a_missing_plugin_or_a_marketplace(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = _marketplace(monkeypatch, _answer())

    assert missing_plugin_hints("workspace-1", ()) == []
    monkeypatch.setattr(dify_config, "MARKETPLACE_ENABLED", False)
    assert missing_plugin_hints("workspace-1", ("acme/search",)) == []
    assert asked == []
