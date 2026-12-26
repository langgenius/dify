"""One operation call, prepared now and run once by whoever holds its secret.

An agent on MCP cannot send a file. Dify gives it a command instead, and the command carries the file to this call.

Encryption: a call is sealed with a key made from the server's secret key and the call's own secret, which only the
command holds. So neither a copy of the store nor the server alone can read the login inside, and a call that opens
proves the secret was right.

Once only: whoever removes the stored call is the one that may run it.
"""

from __future__ import annotations

import json
import secrets
import threading
from typing import Final

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from services.one_shot_call.contracts import CALL_LIFE, CallGoneError, IssuedCall, OneShotCallStore, PlannedCall

_ID_BYTES: Final = 16
_SECRET_BYTES: Final = 32
_KEY_BYTES: Final = 32
_NONCE_BYTES: Final = 12
_KEY_PURPOSE: Final = b"dify one-shot call v1"


class OneShotCallService:
    """Precondition: built once per process, so ``max_active`` bounds the calls that move files in it."""

    def __init__(self, *, store: OneShotCallStore, secret_key: str, max_active: int) -> None:
        self._store = store
        self._secret_key = secret_key.encode()
        self._slots = threading.BoundedSemaphore(max_active)

    def issue(self, call: PlannedCall) -> IssuedCall:
        """Postcondition: ``call`` is stored sealed for ``CALL_LIFE``. Nothing has run."""
        issued = IssuedCall(id=secrets.token_urlsafe(_ID_BYTES), secret=secrets.token_urlsafe(_SECRET_BYTES))
        self._store.create(issued.id, self._seal(issued.id, issued.secret, call), life=CALL_LIFE)
        return issued

    def open(self, call_id: str, secret: str) -> PlannedCall:
        """Postcondition: the unused call the secret opens, still unused. Raises ``CallGoneError``."""
        sealed = self._store.get(call_id)
        if sealed is None:
            raise CallGoneError()
        try:
            plain = AESGCM(self._key(secret)).decrypt(sealed[:_NONCE_BYTES], sealed[_NONCE_BYTES:], call_id.encode())
        except InvalidTag as error:
            raise CallGoneError() from error
        return PlannedCall.model_validate(json.loads(plain))

    def claim(self, call_id: str) -> None:
        """Take the one run of a call that ``open`` gave.

        Postcondition: this caller alone may run it, and nothing of it is stored any more. Raises ``CallGoneError``
        when it expired or another request took it since.
        """
        if not self._store.remove(call_id):
            raise CallGoneError()

    def take_slot(self) -> bool:
        """Postcondition: True when this caller now holds one of the process's slots for moving files."""
        return self._slots.acquire(blocking=False)

    def free_slot(self) -> None:
        """Precondition: the caller holds a slot."""
        self._slots.release()

    def _seal(self, call_id: str, secret: str, call: PlannedCall) -> bytes:
        nonce = secrets.token_bytes(_NONCE_BYTES)
        # ASCII escapes, because JSON text from outside may hold half a surrogate pair, which UTF-8 cannot carry.
        plain = json.dumps(call.model_dump()).encode()
        return nonce + AESGCM(self._key(secret)).encrypt(nonce, plain, call_id.encode())

    def _key(self, secret: str) -> bytes:
        kdf = HKDF(algorithm=SHA256(), length=_KEY_BYTES, salt=secret.encode(), info=_KEY_PURPOSE)
        return kdf.derive(self._secret_key)
