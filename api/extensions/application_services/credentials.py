"""Composition for trusted runtime reads over the shared credential repository."""

from core.helper.encrypter import decrypt_token
from services.credentials.runtime import RuntimeCredentialQuery, RuntimeCredentialService
from services.credentials.runtime_adapters import load_model_schemas, load_tool_decryptor


def build_runtime_credentials(queries: RuntimeCredentialQuery) -> RuntimeCredentialService:
    """Bind runtime capabilities once. Provider state is loaded only within an admitted batch."""
    return RuntimeCredentialService(
        queries=queries, load_models=load_model_schemas, load_tool=load_tool_decryptor, decrypt_token=decrypt_token
    )
