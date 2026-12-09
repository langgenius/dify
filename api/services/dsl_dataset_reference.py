"""Workspace-bound form of the knowledge base references carried by an exported DSL.

Shared by every DSL that exports knowledge base ids (apps and knowledge pipelines).

Invariant: a reference exported by one workspace restores only in that workspace. The key and the IV are
both derived from the workspace id, so the encoding is deterministic. Exported documents depend on the
exact bytes, which is why the derivation, the cipher mode and the padding must not change.
"""

import base64
import hashlib

from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad

_IV_LENGTH = 16


def export_dataset_reference(*, dataset_id: str, workspace_id: str) -> str:
    """Encode a knowledge base id for an exported document.

    Accepts any id text and performs no I/O. The result restores only with the same ``workspace_id``.
    """
    key = _workspace_key(workspace_id)
    cipher = AES.new(key, AES.MODE_CBC, key[:_IV_LENGTH])
    return base64.b64encode(cipher.encrypt(pad(dataset_id.encode(), AES.block_size))).decode()


def restore_dataset_reference(*, reference: object, workspace_id: str) -> str | None:
    """Decode an exported reference, or return None when this workspace did not export it.

    None covers every unusable input: a value that is not text, text that is not base64, a reference
    exported by another workspace, and bytes that are not UTF-8. Performs no I/O and never raises.
    """
    if not isinstance(reference, str):
        return None
    key = _workspace_key(workspace_id)
    cipher = AES.new(key, AES.MODE_CBC, key[:_IV_LENGTH])
    try:
        return unpad(cipher.decrypt(base64.b64decode(reference)), AES.block_size).decode()
    except ValueError:
        # Covers text that is not base64, a ciphertext of the wrong length, bad padding and undecodable bytes.
        return None


def _workspace_key(workspace_id: str) -> bytes:
    return hashlib.sha256(workspace_id.encode()).digest()
