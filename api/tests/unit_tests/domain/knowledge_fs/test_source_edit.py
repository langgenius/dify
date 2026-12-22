"""When an edit of a source needs a new import."""

from collections.abc import Mapping

import pytest

from domain.knowledge_fs.source_edit import (
    ContentEdit,
    ContentSelection,
    KnowledgeFSSourceSelectionKind,
    SourceContent,
    edit_changes_content,
    normalize_source_url,
    selects_other_kind,
)
from enums.knowledge_fs import KnowledgeFSSourceStatus, KnowledgeFSSourceType

WEBSITE = KnowledgeFSSourceSelectionKind.WEBSITE_CRAWL
ONLINE_DOCUMENT = KnowledgeFSSourceSelectionKind.ONLINE_DOCUMENT
ONLINE_DRIVE = KnowledgeFSSourceSelectionKind.ONLINE_DRIVE
# sha256("online-document\0item-1")
ITEM_1_HASH = "64486b1b85bb35fea38b10b5f0549a1e7687fdff3cb742ff3eb75f8f9e0798cf"


def _website(
    metadata: Mapping[str, object], *, status: KnowledgeFSSourceStatus = KnowledgeFSSourceStatus.ACTIVE
) -> SourceContent:
    return SourceContent(
        type=KnowledgeFSSourceType.WEB, status=status, uri="https://example.com/docs", metadata=metadata
    )


def _recorded(*urls: str) -> dict[str, object]:
    return {"__knowledgeFsWebsiteSelection": {"version": 1, "sourceUrls": list(urls)}}


def _edit(
    kind: KnowledgeFSSourceSelectionKind,
    *identities: str,
    uri: str | None = None,
    provider_parameters: Mapping[str, bool | float | str] | None = None,
    metadata: Mapping[str, object] | None = None,
) -> ContentEdit:
    return ContentEdit(
        selection=ContentSelection(kind=kind, identities=identities),
        uri=uri,
        provider_parameters=provider_parameters,
        metadata=metadata,
    )


def test_the_same_urls_in_another_order_and_spelling_need_no_import() -> None:
    source = _website(_recorded("https://Example.com/docs/", "https://example.com:443/blog?page=2"))

    assert not edit_changes_content(
        source, _edit(WEBSITE, "https://example.com/blog?page=2", "https://example.com/docs")
    )


def test_a_url_selected_twice_is_a_change() -> None:
    source = _website(_recorded("https://example.com/a"))

    assert edit_changes_content(source, _edit(WEBSITE, "https://example.com/a", "https://example.com/a/"))


def test_the_recorded_selection_counts_over_the_first_preview_and_the_crawl() -> None:
    source = _website(
        {
            **_recorded("https://example.com/a"),
            "initialPreview": {"requestedSourceUrls": ["https://example.com/b"]},
            "crawled": {"https://example.com/c": {}},
        }
    )

    assert not edit_changes_content(source, _edit(WEBSITE, "https://example.com/a"))
    assert edit_changes_content(source, _edit(WEBSITE, "https://example.com/c"))


@pytest.mark.parametrize(
    ("metadata", "unchanged"),
    [
        (
            {"__knowledgeFsWebsiteSelection": {"version": 2, "sourceUrls": ["x"]}, "crawled": {"https://e.com/a": 1}},
            "https://e.com/a",
        ),
        (
            {"initialPreview": {"canonicalSourceUrls": ["https://e.com/a"], "requestedSourceUrls": ["x"]}},
            "https://e.com/a",
        ),
        (
            {"initialPreview": {"canonicalSourceUrls": [], "requestedSourceUrls": ["https://e.com/a"]}},
            "https://e.com/a",
        ),
        ({"initialPreview": {"requestedSourceUrls": [1]}, "crawled": {"https://e.com/a": {}}}, "https://e.com/a"),
    ],
)
def test_without_a_recorded_selection_the_first_preview_then_the_crawl_counts(
    metadata: dict[str, object], unchanged: str
) -> None:
    assert not edit_changes_content(_website(metadata), _edit(WEBSITE, unchanged))


def test_a_website_with_nothing_recorded_imports_anything_selected() -> None:
    assert edit_changes_content(_website({}), _edit(WEBSITE, "https://e.com/a"))


def test_a_source_in_error_imports_the_same_selection_again() -> None:
    source = _website(_recorded("https://e.com/a"), status=KnowledgeFSSourceStatus.ERROR)

    assert edit_changes_content(source, _edit(WEBSITE, "https://e.com/a"))


@pytest.mark.parametrize(
    "edit",
    [
        _edit(WEBSITE, "https://e.com/a", uri="https://example.com/other"),
        _edit(WEBSITE, "https://e.com/a", provider_parameters={"depth": 3}),
        _edit(WEBSITE, "https://e.com/a", metadata={"team": "docs"}),
    ],
)
def test_another_uri_parameters_or_metadata_value_is_a_change(edit: ContentEdit) -> None:
    source = _website({**_recorded("https://e.com/a"), "parameters": {"depth": 2}})

    assert edit_changes_content(source, edit)


@pytest.mark.parametrize(
    "edit",
    [
        _edit(WEBSITE, "https://e.com/a", uri="https://example.com/docs"),
        _edit(WEBSITE, "https://e.com/a", provider_parameters={"depth": 2}),
        _edit(WEBSITE, "https://e.com/a", metadata={"syncPolicy": {"any": 1}, "parameters": {"depth": 2}}),
    ],
)
def test_the_same_uri_parameters_or_metadata_value_is_no_change(edit: ContentEdit) -> None:
    source = _website({**_recorded("https://e.com/a"), "parameters": {"depth": 2}})

    assert not edit_changes_content(source, edit)


def test_connector_items_are_compared_by_provider_id_hash() -> None:
    source = SourceContent(
        type=KnowledgeFSSourceType.CONNECTOR,
        status=KnowledgeFSSourceStatus.ACTIVE,
        uri="notion://workspace",
        metadata={
            "providerKind": "online-document",
            "__knowledgeFsProviderSelection": {"identityHashes": [ITEM_1_HASH]},
        },
    )

    assert not edit_changes_content(source, _edit(ONLINE_DOCUMENT, "item-1", "item-1"))
    assert edit_changes_content(source, _edit(ONLINE_DOCUMENT, "item-1", "item-2"))


@pytest.mark.parametrize(
    ("source", "kind"),
    [
        (_website({}), ONLINE_DOCUMENT),
        (
            SourceContent(
                type=KnowledgeFSSourceType.CONNECTOR,
                status=KnowledgeFSSourceStatus.ERROR,
                uri="drive://root",
                metadata={"providerKind": "online-drive"},
            ),
            WEBSITE,
        ),
        (_website({"providerKind": "online-document"}), ONLINE_DRIVE),
    ],
)
def test_another_kind_of_content_is_told_apart(source: SourceContent, kind: KnowledgeFSSourceSelectionKind) -> None:
    assert selects_other_kind(source, ContentSelection(kind=kind, identities=("x",)))


def test_the_same_kind_of_content_is_not_another_kind() -> None:
    assert not selects_other_kind(_website({}), ContentSelection(kind=WEBSITE, identities=("x",)))


def test_an_unknown_provider_kind_takes_any_kind_of_content() -> None:
    source = _website({"providerKind": "website"})

    assert not selects_other_kind(source, ContentSelection(kind=ONLINE_DRIVE, identities=("file-1",)))
    assert edit_changes_content(source, _edit(ONLINE_DRIVE, "file-1"))


@pytest.mark.parametrize(
    ("url", "identity"),
    [
        (" HTTPS://Example.COM:443/docs/ ", "https://example.com/docs"),
        ("http://example.com:80", "http://example.com/"),
        ("http://example.com:8080/a?b=1#frag", "http://example.com:8080/a?b=1"),
        ("http://[::1]:9/x/", "http://[::1]:9/x"),
        ("http://example.com:99999/a", "http://example.com:99999/a"),
        ("ftp://example.com/a/", "ftp://example.com/a/"),
        ("not a url", "not a url"),
    ],
)
def test_url_identity(url: str, identity: str) -> None:
    assert normalize_source_url(url) == identity
