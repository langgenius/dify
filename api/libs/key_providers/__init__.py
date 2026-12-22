import base64
from collections.abc import Callable

from libs.key_providers.base import BaseKeyProvider

__all__ = ["BaseKeyProvider", "generate_key_pair", "prepare_token_encryption"]


def generate_key_pair(tenant_id: str) -> str:
    """
    Provision the tenant credential encryption key using the configured KEY_PROVIDER_TYPE.

    Returns the opaque reference to be stored in Tenant.encrypt_public_key.
    """
    from extensions.ext_key_provider import key_provider_manager

    return key_provider_manager.provider.generate_key_pair(tenant_id)


def prepare_token_encryption(tenant_id: str) -> Callable[[str], str]:
    """
    Look the tenant's encryption key up now and return a function that encrypts tokens later.

    The returned function reads no database, so a caller can prepare it before opening a
    transaction and use it inside. Its output is the stored form that
    ``core.helper.encrypter.decrypt_token`` reads.
    """
    from extensions.ext_key_provider import key_provider_manager

    provider = key_provider_manager.provider
    encoding = provider.get_encrypt_encoding(tenant_id)

    def encrypt(token: str) -> str:
        return base64.b64encode(provider.encrypt_with_encoding(token, encoding)).decode()

    return encrypt
