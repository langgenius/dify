from services.knowledge_fs.capability_keys.contracts import PublicKey, PublicKeySource


class CapabilityKeysService:
    def __init__(self, *, keys: PublicKeySource) -> None:
        self._keys = keys

    def public_keys(self) -> tuple[PublicKey, ...] | None:
        return self._keys.public_keys()
