"""Fetching a DSL document from a link, shared by every DSL import flow.

Kept apart from ``services.dsl_content`` because fetching needs the SSRF-guarded HTTP client, which
framework-neutral slices must not import.
"""

from services.agent.errors import InvalidRosterAgentPackageError, RosterAgentPackageTooLargeError
from services.app_import_source import download_app_import_source
from services.dsl_content import DSL_MAX_SIZE


class YamlUrlFetchError(Exception):
    """The document at a link could not be fetched, is too large, is not UTF-8 text, or is empty."""


def fetch_yaml_url(yaml_url: str) -> str:
    """The YAML text at a URL, read no further than the size limit; a GitHub blob link reads its raw file.

    Any error while fetching becomes ``YamlUrlFetchError``: a Dify file link is served from storage, whose
    backends raise too many error types to name.
    """
    try:
        with download_app_import_source(yaml_url, max_bytes=DSL_MAX_SIZE) as source:
            content = source.read().decode("utf-8")
    except RosterAgentPackageTooLargeError as error:
        raise YamlUrlFetchError("File size exceeds the limit of 10MB") from error
    except InvalidRosterAgentPackageError as error:
        raise YamlUrlFetchError(f"Error fetching YAML from URL: {error.__cause__ or error.description}") from (
            error.__cause__ or error
        )
    except Exception as error:
        raise YamlUrlFetchError(f"Error fetching YAML from URL: {error}") from error
    if not content:
        raise YamlUrlFetchError("Empty content from url")
    return content
