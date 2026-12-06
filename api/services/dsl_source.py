"""Fetching a DSL document from a link, shared by every DSL import flow.

Kept apart from ``services.dsl_content`` because fetching needs the SSRF-guarded HTTP client, which
framework-neutral slices must not import.
"""

from urllib.parse import urlparse

import httpx

from core.file import remote_fetcher
from core.tools.errors import ToolSSRFError
from libs.url_utils import github_blob_to_raw_url
from services.dsl_content import DSL_MAX_SIZE, dsl_content_size


class YamlUrlFetchError(Exception):
    """The document at a link could not be fetched, is too large, is not UTF-8 text, or is empty."""


def fetch_yaml_url(yaml_url: str) -> str:
    """The YAML text at a URL, fetched as AppDslService.import_app does; a GitHub blob link reads its raw file."""
    try:
        response = remote_fetcher.make_request("GET", _download_url(yaml_url), follow_redirects=True, timeout=(10, 10))
        response.raise_for_status()
        raw_content = response.content
        if dsl_content_size(raw_content) > DSL_MAX_SIZE:
            raise YamlUrlFetchError("File size exceeds the limit of 10MB")
        content = raw_content.decode("utf-8")
    except (
        httpx.HTTPError,
        httpx.InvalidURL,
        remote_fetcher.max_retries_exceeded_error,
        ToolSSRFError,
        UnicodeDecodeError,
    ) as e:
        raise YamlUrlFetchError(f"Error fetching YAML from URL: {str(e)}") from e
    if not content:
        raise YamlUrlFetchError("Empty content from url")
    return content


def _download_url(yaml_url: str) -> str:
    """The URL to request: a link to a YAML file on a GitHub page is read from its raw file."""
    try:
        is_yaml_file = urlparse(yaml_url).path.endswith((".yml", ".yaml"))
    except ValueError as e:
        # ``urlparse`` refuses a malformed host, such as an unclosed IPv6 bracket, with a bare ValueError.
        raise YamlUrlFetchError(f"Error fetching YAML from URL: {str(e)}") from e
    return (github_blob_to_raw_url(yaml_url) if is_yaml_file else yaml_url).strip()
