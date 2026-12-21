"""One operation call, prepared now and run once by whoever holds its secret.

An agent on MCP cannot send a file. Dify gives it a command instead, and the command carries the file to this call.

Encryption: a record is sealed with a key made from the server's secret key and the call's own secret, which only the
command holds. So neither a copy of the store nor the server alone can read the login inside, and a record that opens
proves the secret was right.

Once only: every change of state replaces the exact record it read. The one way to a second run is a store that loses
a write it had confirmed.
"""

from __future__ import annotations

import json
import secrets
import threading
from collections.abc import Mapping
from typing import Any, Final

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from services.one_shot_call.contracts import (
    CALL_LIFE,
    MAX_KEPT_ANSWER_BYTES,
    CallGoneError,
    CallRecord,
    CallState,
    CallTakenError,
    IssuedCall,
    KeptAnswer,
    OneShotCallStore,
    OpenedCall,
    PlannedCall,
)

_ID_BYTES: Final = 16
_SECRET_BYTES: Final = 32
_KEY_BYTES: Final = 32
_NONCE_BYTES: Final = 12
_KEY_PURPOSE: Final = b"dify one-shot call v1"
_TRUNCATED_KEY: Final = "truncated"


class OneShotCallService:
    """Precondition: built once per process, so ``max_active`` bounds the calls that move files in it."""

    def __init__(self, *, store: OneShotCallStore, secret_key: str, max_active: int) -> None:
        self._store = store
        self._secret_key = secret_key.encode()
        self._slots = threading.BoundedSemaphore(max_active)

    def issue(self, call: PlannedCall) -> IssuedCall:
        """Postcondition: ``call`` is stored sealed for ``CALL_LIFE``. Nothing has run."""
        issued = IssuedCall(id=secrets.token_urlsafe(_ID_BYTES), secret=secrets.token_urlsafe(_SECRET_BYTES))
        self._store.create(issued.id, self._seal(issued.id, issued.secret, CallRecord(call=call)), life=CALL_LIFE)
        return issued

    def open(self, call_id: str, secret: str) -> OpenedCall:
        """Postcondition: the live call the secret opens, unchanged. Raises ``CallGoneError``."""
        sealed = self._store.get(call_id)
        if sealed is None:
            raise CallGoneError()
        try:
            plain = AESGCM(self._key(secret)).decrypt(sealed[:_NONCE_BYTES], sealed[_NONCE_BYTES:], call_id.encode())
        except InvalidTag as error:
            raise CallGoneError() from error
        return OpenedCall(id=call_id, secret=secret, sealed=sealed, record=CallRecord.model_validate(json.loads(plain)))

    def claim(self, opened: OpenedCall) -> OpenedCall:
        """Take the one run of the call.

        Precondition: ``opened`` was read unused.
        Postcondition: this caller alone may run it. A call that changes something is marked running; one that only
        reads is gone. Raises ``CallTakenError`` when the stored record is no longer the one read.
        """
        if not opened.record.call.changes:
            if not self._store.remove(opened.id, expected=opened.sealed):
                raise CallTakenError()
            return opened
        running = self._moved(opened, CallRecord(call=opened.record.call, state=CallState.RUNNING))
        if running is None:
            raise CallTakenError()
        return running

    def finish(self, running: OpenedCall, answer: KeptAnswer) -> None:
        """Keep the answer for the same command run again.

        Precondition: ``running`` came from ``claim`` of a call that changes something.
        Postcondition: the answer is kept for what is left of the call's life, or nothing is when that has ended.
        """
        record = CallRecord(call=running.record.call, state=CallState.FINISHED, answer=_short(answer))
        self._moved(running, record)

    def take_slot(self) -> bool:
        """Postcondition: True when this caller now holds one of the process's slots for moving files."""
        return self._slots.acquire(blocking=False)

    def free_slot(self) -> None:
        """Precondition: the caller holds a slot."""
        self._slots.release()

    def _moved(self, opened: OpenedCall, record: CallRecord) -> OpenedCall | None:
        sealed = self._seal(opened.id, opened.secret, record)
        if not self._store.replace(opened.id, expected=opened.sealed, sealed=sealed):
            return None
        return OpenedCall(id=opened.id, secret=opened.secret, sealed=sealed, record=record)

    def _seal(self, call_id: str, secret: str, record: CallRecord) -> bytes:
        nonce = secrets.token_bytes(_NONCE_BYTES)
        # ASCII escapes, because JSON text from outside may hold half a surrogate pair, which UTF-8 cannot carry.
        plain = json.dumps(record.model_dump()).encode()
        return nonce + AESGCM(self._key(secret)).encrypt(nonce, plain, call_id.encode())

    def _key(self, secret: str) -> bytes:
        kdf = HKDF(algorithm=SHA256(), length=_KEY_BYTES, salt=secret.encode(), info=_KEY_PURPOSE)
        return kdf.derive(self._secret_key)


def _short(answer: KeptAnswer) -> KeptAnswer:
    """Postcondition: ``answer``, or over ``MAX_KEPT_ANSWER_BYTES`` only the plain top-level values that fit, the
    shortest first, marked truncated, so a second try still learns whether the draft was saved."""
    if _size(answer.body) <= MAX_KEPT_ANSWER_BYTES:
        return answer
    kept: dict[str, Any] = {_TRUNCATED_KEY: True}
    if isinstance(answer.body, Mapping):
        plain = {key: value for key, value in answer.body.items() if not isinstance(value, (Mapping, list))}
        for key in sorted(plain, key=lambda name: _size(plain[name])):
            if _size({**kept, key: plain[key]}) <= MAX_KEPT_ANSWER_BYTES:
                kept[key] = plain[key]
    return KeptAnswer(status=answer.status, body=kept)


def _size(body: Any) -> int:
    return len(json.dumps(body))
