"""Read the pipeline catalog bundled with the API distribution."""

import json
from functools import cache
from importlib.resources import files
from typing import Any


@cache
def _bundled_templates() -> dict[str, Any]:
    data = json.loads(files("constants").joinpath("pipeline_templates.json").read_text(encoding="utf-8"))
    return data["pipeline_templates"]


class BuiltInPipelineTemplateRetrieval:
    def get_pipeline_templates(self, language: str, workspace_id: str) -> dict[str, Any]:
        """Return bundled metadata for the requested locale; public templates have no workspace scope."""
        del workspace_id
        return _bundled_templates().get(language, {"pipeline_templates": []})

    def get_pipeline_template_detail(self, template_id: str, workspace_id: str) -> dict[str, Any] | None:
        """Read a public template by ID, returning None if the bundle does not contain it."""
        del workspace_id
        return _bundled_templates().get(template_id)
