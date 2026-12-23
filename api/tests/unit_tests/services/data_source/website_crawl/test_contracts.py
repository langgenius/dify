"""Crawl options: the path filters a provider reads."""

import pytest

from services.data_source.website_crawl.contracts import CrawlOptions


def test_path_filters_are_comma_separated_patterns() -> None:
    options = CrawlOptions(includes="blog/*,docs/*", excludes="admin/*")

    assert options.include_paths() == ["blog/*", "docs/*"]
    assert options.exclude_paths() == ["admin/*"]


@pytest.mark.parametrize("value", [None, ""])
def test_an_absent_or_empty_path_filter_means_no_filter(value: str | None) -> None:
    options = CrawlOptions(includes=value, excludes=value)

    assert options.include_paths() == []
    assert options.exclude_paths() == []
