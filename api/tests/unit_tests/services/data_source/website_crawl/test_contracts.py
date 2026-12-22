"""Crawl options: the path filters a provider reads."""

import pytest

from services.data_source.website_crawl.contracts import CrawlOptions
from services.data_source.website_crawl.errors import WebsiteCrawlInputError


def test_path_filters_are_comma_separated_patterns() -> None:
    options = CrawlOptions(includes="blog/*,docs/*", excludes="admin/*")

    assert options.include_paths() == ["blog/*", "docs/*"]
    assert options.exclude_paths() == ["admin/*"]


@pytest.mark.parametrize("value", [None, ""])
def test_an_absent_or_empty_path_filter_means_no_filter(value: object) -> None:
    options = CrawlOptions(includes=value, excludes=value)

    assert options.include_paths() == []
    assert options.exclude_paths() == []


@pytest.mark.parametrize("value", [["archive/*"], [], 7, 0, False])
def test_a_path_filter_that_is_not_text_is_refused_when_read(value: object) -> None:
    options = CrawlOptions(includes=value, excludes=value)

    with pytest.raises(WebsiteCrawlInputError, match="includes must be a comma-separated string"):
        options.include_paths()
    with pytest.raises(WebsiteCrawlInputError, match="excludes must be a comma-separated string"):
        options.exclude_paths()
