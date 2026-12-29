from __future__ import annotations

from datetime import timedelta

import pytest

from services.one_shot_call import (
    CallGoneError,
    CallPart,
    OneShotCallService,
    PlannedCall,
)
from services.one_shot_call.contracts import CALL_LIFE
from tests.helpers.unit.one_shot_calls import MemoryOneShotCallStore

LOGIN = "Bearer dfoa_very_private"


def _planned() -> PlannedCall:
    return PlannedCall(
        op="import.console_app.package",
        input={"app_id": "a1", "files": "p0", "odd": "\ud800"},
        catalog="c1",
        authorization=LOGIN,
        trace_id=None,
        parts=(
            CallPart(
                name="p0", field="files", file_name="my.zip", mime_type="application/zip", folder=True, sha256="ab"
            ),
        ),
    )


@pytest.fixture
def store() -> MemoryOneShotCallStore:
    return MemoryOneShotCallStore()


@pytest.fixture
def calls(store: MemoryOneShotCallStore) -> OneShotCallService:
    return OneShotCallService(store=store, secret_key="server-key", max_active=1)


# spec: file-handling/refuse-a-one-shot-call-that-no-longer-opens
def test_the_store_holds_no_readable_login_or_input_and_only_for_five_minutes(
    calls: OneShotCallService, store: MemoryOneShotCallStore
) -> None:
    issued = calls.issue(_planned())

    sealed = store.records[issued.id]
    assert timedelta(minutes=5) == CALL_LIFE == store.lives[issued.id]
    for text in (LOGIN, issued.secret, "import.console_app.package", "my.zip"):
        assert text.encode() not in sealed


def test_unknown_wrong_secret_other_id_and_other_server_key_answer_the_same(
    calls: OneShotCallService, store: MemoryOneShotCallStore
) -> None:
    issued, other = calls.issue(_planned()), calls.issue(_planned())
    foreign = OneShotCallService(store=store, secret_key="another-key", max_active=1)

    for service, call_id, secret in (
        (calls, "unknown", issued.secret),
        (calls, issued.id, "wrong"),
        (calls, other.id, issued.secret),
        (foreign, issued.id, issued.secret),
    ):
        with pytest.raises(CallGoneError):
            service.open(call_id, secret)


def test_a_record_moved_to_another_id_does_not_open(calls: OneShotCallService, store: MemoryOneShotCallStore) -> None:
    issued = calls.issue(_planned())
    store.records["moved"] = store.records[issued.id]

    with pytest.raises(CallGoneError):
        calls.open("moved", issued.secret)


def test_two_uses_that_read_the_same_call_cannot_both_claim_it(calls: OneShotCallService) -> None:
    issued = calls.issue(_planned())
    for _ in range(2):
        calls.open(issued.id, issued.secret)

    calls.claim(issued.id)

    with pytest.raises(CallGoneError):
        calls.claim(issued.id)
