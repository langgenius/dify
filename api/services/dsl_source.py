"""Fetching a DSL document from a link, shared by every DSL import flow.

Kept apart from ``services.dsl_content`` because fetching needs the SSRF-guarded HTTP client, which
framework-neutral slices must not import.
"""

from urllib.parse import urlparse

from core.file import remote_fetcher
from libs.url_utils import github_blob_to_raw_url
from services.dsl_content import DSL_MAX_SIZE, dsl_content_size


class YamlUrlFetchError(ValueError):
    pass


def fetch_yaml_url(yaml_url: str) -> str:
    """The YAML text at a URL, fetched as AppDslService.import_app does; a GitHub blob link reads its raw file."""
    try:
        parsed_url = urlparse(yaml_url)
        if parsed_url.path.endswith((".yml", ".yaml")):
            yaml_url = github_blob_to_raw_url(yaml_url)
        response = remote_fetcher.make_request("GET", yaml_url.strip(), follow_redirects=True, timeout=(10, 10))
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
