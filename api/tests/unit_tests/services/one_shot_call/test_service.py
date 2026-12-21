from __future__ import annotations

from datetime import timedelta

import pytest

from services.one_shot_call import (
    CallGoneError,
    CallPart,
    CallState,
    CallTakenError,
    KeptAnswer,
    OneShotCallService,
    PlannedCall,
)
from services.one_shot_call.contracts import CALL_LIFE, MAX_KEPT_ANSWER_BYTES
from tests.helpers.unit.one_shot_calls import MemoryOneShotCallStore

LOGIN = "Bearer dfoa_very_private"


def _planned(*, changes: bool = True) -> PlannedCall:
    return PlannedCall(
        op="import.console_app.package",
        input={"app_id": "a1", "files": "p0", "odd": "\ud800"},
        catalog="c1",
        authorization=LOGIN,
        trace_id=None,
        changes=changes,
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


def test_an_issued_call_opens_unused_with_everything_it_was_given(calls: OneShotCallService) -> None:
    issued = calls.issue(_planned())

    opened = calls.open(issued.id, issued.secret)

    assert opened.record.call == _planned()
    assert opened.record.state is CallState.UNUSED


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


def test_two_uses_that_read_the_same_record_cannot_both_claim_it(calls: OneShotCallService) -> None:
    for changes in (True, False):
        issued = calls.issue(_planned(changes=changes))
        first, second = calls.open(issued.id, issued.secret), calls.open(issued.id, issued.secret)

        calls.claim(first)

        with pytest.raises(CallTakenError):
            calls.claim(second)


def test_a_claimed_read_is_gone(calls: OneShotCallService, store: MemoryOneShotCallStore) -> None:
    issued = calls.issue(_planned(changes=False))

    calls.claim(calls.open(issued.id, issued.secret))

    assert store.records == {}


def test_a_change_goes_from_running_to_finished_with_its_answer(calls: OneShotCallService) -> None:
    issued = calls.issue(_planned())
    answer = KeptAnswer(status=200, body={"saved": True})

    running = calls.claim(calls.open(issued.id, issued.secret))
    assert calls.open(issued.id, issued.secret).record.state is CallState.RUNNING
    calls.finish(running, answer)

    record = calls.open(issued.id, issued.secret).record
    assert (record.state, record.answer) == (CallState.FINISHED, answer)


def test_an_expired_call_cannot_be_claimed_or_brought_back(
    calls: OneShotCallService, store: MemoryOneShotCallStore
) -> None:
    issued, late = calls.issue(_planned()), calls.issue(_planned())
    opened = calls.open(issued.id, issued.secret)
    running = calls.claim(calls.open(late.id, late.secret))
    store.records.clear()

    with pytest.raises(CallTakenError):
        calls.claim(opened)
    calls.finish(running, KeptAnswer(status=200, body={}))

    assert store.records == {}


@pytest.mark.parametrize(
    ("body", "kept"),
    [
        ({"saved": True, "job": None, "big": ["x" * MAX_KEPT_ANSWER_BYTES]}, {"saved": True, "job": None}),
        ({"answer": "x" * MAX_KEPT_ANSWER_BYTES, "saved": True, "id": "j"}, {"saved": True, "id": "j"}),
        (["x" * MAX_KEPT_ANSWER_BYTES], {}),
    ],
    ids=["long list", "long text", "not an object"],
)
def test_a_long_answer_is_kept_short_and_says_so(
    calls: OneShotCallService, body: object, kept: dict[str, object]
) -> None:
    issued = calls.issue(_planned())

    calls.finish(calls.claim(calls.open(issued.id, issued.secret)), KeptAnswer(status=200, body=body))

    answer = calls.open(issued.id, issued.secret).record.answer
    assert answer == KeptAnswer(status=200, body={**kept, "truncated": True})


def test_no_more_calls_move_files_than_the_process_allows(calls: OneShotCallService) -> None:
    assert calls.take_slot()
    assert not calls.take_slot()
    calls.free_slot()
    assert calls.take_slot()
