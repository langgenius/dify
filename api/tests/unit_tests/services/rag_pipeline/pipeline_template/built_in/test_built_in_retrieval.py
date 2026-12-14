from services.rag_pipeline.pipeline_template.built_in.built_in_retrieval import BuiltInPipelineTemplateRetrieval


def test_bundled_catalog_resolves_listed_templates_without_a_request_context() -> None:
    catalog = BuiltInPipelineTemplateRetrieval()
    items = catalog.get_pipeline_templates("en-US", "workspace")["pipeline_templates"]
    assert items
    detail = catalog.get_pipeline_template_detail(items[0]["id"], "workspace")
    assert detail is not None
    assert detail["name"] == items[0]["name"]
    assert catalog.get_pipeline_template_detail("missing", "workspace") is None
    assert catalog.get_pipeline_templates("unknown", "workspace") == {"pipeline_templates": []}
