"""Workspace-scoped secret codec shared by control and native worker roots."""

import hmac

from core.helper.encrypter import batch_decrypt_token, encrypt_token


class WorkspaceExternalSecretCodec:
    def encrypt(self, tenant_id: str, plaintext: str) -> str:
        return encrypt_token(tenant_id, plaintext)

    def decrypt(self, tenant_id: str, ciphertext: str) -> str:
        return batch_decrypt_token(tenant_id, [ciphertext])[0]

    def matches(self, tenant_id: str, ciphertext: str, plaintext: str) -> bool:
        return hmac.compare_digest(self.decrypt(tenant_id, ciphertext), plaintext)
