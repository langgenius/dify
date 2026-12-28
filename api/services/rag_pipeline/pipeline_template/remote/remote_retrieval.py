"""Read the official pipeline catalog with the local database as a fallback."""

import logging
from typing import Any

import httpx

from services.rag_pipeline.pipeline_template.application import PipelineTemplateCatalog

logger = logging.getLogger(__name__)


def _read_catalog(url: str, *, params: dict[str, str] | None = None) -> dict[str, Any]:
    response = httpx.get(url, params=params, timeout=httpx.Timeout(10.0, connect=3.0))
    if response.status_code != httpx.codes.OK:
        raise ValueError(f"Pipeline catalog returned HTTP {response.status_code}")
    return response.json()


class RemotePipelineTemplateRetrieval:
    def __init__(self, base_url: str, fallback: PipelineTemplateCatalog):
        self._url = f"{base_url}/pipeline-templates"
        self._fallback = fallback

    def get_pipeline_template_detail(self, template_id: str, workspace_id: str) -> dict[str, Any] | None:
        """Read one public template, falling back to its database copy if the catalog is unavailable."""
        try:
            return _read_catalog(f"{self._url}/{template_id}")
        except (httpx.HTTPError, ValueError):
            logger.warning("Could not fetch pipeline template %s; using local catalog", template_id, exc_info=True)
            return self._fallback.get_pipeline_template_detail(template_id, workspace_id)

    def get_pipeline_templates(self, language: str, workspace_id: str) -> dict[str, Any]:
        """Read the requested locale with the same database fallback as template details."""
        try:
            return _read_catalog(self._url, params={"language": language})
        except (httpx.HTTPError, ValueError):
            logger.warning("Could not fetch pipeline templates for %s; using local catalog", language, exc_info=True)
            return self._fallback.get_pipeline_templates(language, workspace_id)
