import httpx
import pytest

from services.rag_pipeline.pipeline_template.remote.remote_retrieval import RemotePipelineTemplateRetrieval


class FallbackCatalog:
    def get_pipeline_templates(self, language: str, workspace_id: str) -> dict[str, object]:
        assert workspace_id == "workspace"
        return {"pipeline_templates": [{"id": "local", "language": language}]}

    def get_pipeline_template_detail(self, template_id: str, workspace_id: str) -> dict[str, object]:
        assert workspace_id == "workspace"
        return {"id": template_id, "name": "local"}


@pytest.mark.parametrize("failure", [None, "status", "partial", "json", "connection"])
def test_remote_catalog_reads_and_falls_back_on_unavailable_responses(
    failure: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    catalog = RemotePipelineTemplateRetrieval("https://example.com", FallbackCatalog())

    def get(url: str, *, params: dict[str, str] | None = None, **_options: object) -> httpx.Response:
        request = httpx.Request("GET", url, params=params)
        if failure == "connection":
            raise httpx.ConnectError("offline", request=request)
        if failure == "json":
            return httpx.Response(200, text="not json", request=request)
        if failure == "partial":
            return httpx.Response(206, json={"unexpected": "partial"}, request=request)
        if failure == "status":
            return httpx.Response(404, request=request)
        if params:
            assert params == {"language": "ja-JP"}
            return httpx.Response(200, json={"pipeline_templates": [{"id": "remote"}]}, request=request)
        assert url.endswith("/pipeline-templates/one")
        return httpx.Response(200, json={"id": "one", "name": "remote"}, request=request)

    monkeypatch.setattr(httpx, "get", get)
    assert catalog.get_pipeline_templates("ja-JP", "workspace") == {
        "pipeline_templates": [{"id": "local", "language": "ja-JP"}] if failure else [{"id": "remote"}]
    }
    assert catalog.get_pipeline_template_detail("one", "workspace") == {
        "id": "one",
        "name": "local" if failure else "remote",
    }
