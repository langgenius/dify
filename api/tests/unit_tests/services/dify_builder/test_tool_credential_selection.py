"""Golden: Dify Builder's exact Tool account selection, before it moves to the credential service.

Pins every branch of ``_selected_credential_metadata`` as it behaves today, so the move can be
proven to give the same results.
"""

from unittest.mock import create_autospec

import pytest

from services.credentials.query import CredentialQuery, ToolCredentialMetadata
from services.dify_builder.tool_declarations import (
    ToolDeclaration,
    _selected_credential_metadata,
    selected_credential_is_available,
)

TENANT_ID = "tenant-1"
ACTOR_ID = "account-1"
SELECTED_ID = "6d2666fc-0b4e-4d8e-9a0c-6a1d2b3c4d5e"
OTHER_ID = "a041330f-1c2d-4e5f-8a9b-0c1d2e3f4a5b"

NATIVE = ToolDeclaration(provider="google", needs_credentials=True, is_plugin=False)
PLUGIN = ToolDeclaration(provider="langgenius/tavily/tavily", needs_credentials=True, is_plugin=True)
NO_ACCOUNT = ToolDeclaration(provider="time", needs_credentials=False, is_plugin=False)


def _query(returns: object = None, raises: Exception | None = None):
    query = create_autospec(CredentialQuery, instance=True, spec_set=True)
    if raises is not None:
        query.resolve_tool_credential_metadata.side_effect = raises
    else:
        query.resolve_tool_credential_metadata.return_value = returns
    return query


def _select(query, declaration: ToolDeclaration, credential_id: object, actor_id: str | None = ACTOR_ID):
    return _selected_credential_metadata(
        query=query,
        tenant_id=TENANT_ID,
        actor_id=actor_id,
        declaration=declaration,
        credential_id=credential_id,
    )


def test_tool_without_accounts_selects_nothing_and_never_queries():
    query = _query()

    assert _select(query, NO_ACCOUNT, SELECTED_ID) is None
    assert selected_credential_is_available(
        query=query, tenant_id=TENANT_ID, actor_id=ACTOR_ID, declaration=NO_ACCOUNT, credential_id=SELECTED_ID
    )
    query.resolve_tool_credential_metadata.assert_not_called()


@pytest.mark.parametrize(
    "credential_id",
    [
        pytest.param(123, id="not a string"),
        pytest.param(b"6d2666fc", id="bytes"),
        pytest.param("not-a-uuid", id="not a uuid"),
        pytest.param(SELECTED_ID.upper(), id="uppercase uuid"),
        pytest.param(SELECTED_ID.replace("-", ""), id="uuid without dashes"),
        pytest.param("{" + SELECTED_ID + "}", id="braced uuid"),
    ],
)
def test_a_supplied_id_that_is_not_a_canonical_uuid_selects_nothing_without_a_query(credential_id: object):
    query = _query(returns=ToolCredentialMetadata(id=SELECTED_ID, provider="google"))

    assert _select(query, NATIVE, credential_id) is None
    assert not selected_credential_is_available(
        query=query, tenant_id=TENANT_ID, actor_id=ACTOR_ID, declaration=NATIVE, credential_id=credential_id
    )
    query.resolve_tool_credential_metadata.assert_not_called()


@pytest.mark.parametrize("credential_id", [None, ""], ids=["none", "empty"])
def test_no_supplied_id_asks_for_the_native_default(credential_id: object):
    default = ToolCredentialMetadata(id=OTHER_ID, provider="google")
    query = _query(returns=default)

    assert _select(query, NATIVE, credential_id) == default
    query.resolve_tool_credential_metadata.assert_called_once_with(
        workspace_id=TENANT_ID,
        provider="google",
        legacy_provider=None,
        actor_id=ACTOR_ID,
        credential_id=None,
    )


def test_a_canonical_id_is_asked_for_exactly_and_returned_when_it_matches():
    selected = ToolCredentialMetadata(id=SELECTED_ID, provider="google")
    query = _query(returns=selected)

    assert _select(query, NATIVE, SELECTED_ID) == selected
    query.resolve_tool_credential_metadata.assert_called_once_with(
        workspace_id=TENANT_ID,
        provider="google",
        legacy_provider=None,
        actor_id=ACTOR_ID,
        credential_id=SELECTED_ID,
    )


def test_an_absent_actor_is_passed_through_unchanged():
    query = _query(returns=ToolCredentialMetadata(id=SELECTED_ID, provider="google"))

    _select(query, NATIVE, SELECTED_ID, actor_id=None)

    assert query.resolve_tool_credential_metadata.call_args.kwargs["actor_id"] is None


def test_a_query_answer_for_another_id_never_falls_back():
    query = _query(returns=ToolCredentialMetadata(id=OTHER_ID, provider="google"))

    assert _select(query, NATIVE, SELECTED_ID) is None


@pytest.mark.parametrize("answer", [None, "6d2666fc", {"id": SELECTED_ID, "provider": "google"}])
def test_an_answer_that_is_not_metadata_selects_nothing(answer: object):
    query = _query(returns=answer)

    assert _select(query, NATIVE, SELECTED_ID) is None


def test_a_native_tool_accepts_only_its_exact_provider_name():
    query = _query(returns=ToolCredentialMetadata(id=SELECTED_ID, provider="langgenius/google/google"))

    assert _select(query, NATIVE, SELECTED_ID) is None


def test_a_plugin_tool_asks_with_its_short_name_as_the_legacy_provider():
    query = _query(returns=ToolCredentialMetadata(id=SELECTED_ID, provider="langgenius/tavily/tavily"))

    _select(query, PLUGIN, SELECTED_ID)

    assert query.resolve_tool_credential_metadata.call_args.kwargs["legacy_provider"] == "tavily"


@pytest.mark.parametrize(
    ("answered_provider", "selected"),
    [
        pytest.param("langgenius/tavily/tavily", True, id="exact plugin id"),
        pytest.param("tavily", True, id="legacy short name of the same plugin"),
        pytest.param("acme/tavily/tavily", False, id="same short name, another organization"),
        pytest.param("langgenius/other/other", False, id="another plugin"),
        pytest.param("a/b", False, id="invalid provider id"),
    ],
)
def test_a_plugin_tool_accepts_its_canonical_provider_chain_only(answered_provider: str, selected: bool):
    metadata = ToolCredentialMetadata(id=SELECTED_ID, provider=answered_provider)
    query = _query(returns=metadata)

    assert (_select(query, PLUGIN, SELECTED_ID) == metadata) is selected
    assert (
        selected_credential_is_available(
            query=query, tenant_id=TENANT_ID, actor_id=ACTOR_ID, declaration=PLUGIN, credential_id=SELECTED_ID
        )
        is selected
    )


def test_a_query_failure_propagates():
    query = _query(raises=RuntimeError("database unavailable"))

    with pytest.raises(RuntimeError, match="database unavailable"):
        _select(query, NATIVE, SELECTED_ID)
