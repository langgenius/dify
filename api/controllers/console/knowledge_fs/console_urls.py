"""Absolute console API links the KnowledgeFS routes hand to the browser."""

from configs import dify_config


def knowledge_fs_console_api_url(path: str) -> str:
    """Return the console API URL of ``path``, relative when no public console API URL is configured."""
    base_url = str(dify_config.CONSOLE_API_URL or "").strip().rstrip("/")
    if not base_url:
        return f"/console/api{path}"
    if base_url.endswith("/console/api"):
        return f"{base_url}{path}"
    return f"{base_url}/console/api{path}"
