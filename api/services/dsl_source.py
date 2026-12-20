"""Fetching a DSL document from a link, shared by every DSL import flow.

Kept apart from ``services.dsl_content`` because fetching needs the SSRF-guarded HTTP client, which
framework-neutral slices must not import.
"""

from urllib.parse import urlparse

from core.file import remote_fetcher
from libs.url_utils import github_blob_to_raw_url
from services.dsl_content import DSL_MAX_SIZE, dsl_content_size


class YamlUrlFetchError(Exception):
    """The document at a link could not be fetched, is too large, is not UTF-8 text, or is empty."""


def fetch_yaml_url(yaml_url: str) -> str:
    """The YAML text at a URL, fetched as AppDslService.import_app does; a GitHub blob link reads its raw file.

    Any error while fetching becomes ``YamlUrlFetchError``, as before this module existed: a Dify file link
    is served from storage, whose backends raise too many error types to name.
    """
    try:
        response = remote_fetcher.make_request("GET", _download_url(yaml_url), follow_redirects=True, timeout=(10, 10))
        response.raise_for_status()
        raw_content = response.content
        if dsl_content_size(raw_content) > DSL_MAX_SIZE:
            raise YamlUrlFetchError("File size exceeds the limit of 10MB")
        content = raw_content.decode("utf-8")
    except YamlUrlFetchError:
        raise
    except Exception as e:
        raise YamlUrlFetchError(f"Error fetching YAML from URL: {str(e)}") from e
    if not content:
        raise YamlUrlFetchError("Empty content from url")
    return content


def _download_url(yaml_url: str) -> str:
    """The URL to request: a link to a YAML file on a GitHub page is read from its raw file."""
    is_yaml_file = urlparse(yaml_url).path.endswith((".yml", ".yaml"))
    return (github_blob_to_raw_url(yaml_url) if is_yaml_file else yaml_url).strip()
