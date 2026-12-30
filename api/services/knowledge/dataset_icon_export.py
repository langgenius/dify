"""Storage access for portable dataset icon bytes at the DSL export boundary."""

from extensions.ext_storage import storage


def load_dataset_icon_bytes(key: str) -> bytes:
    return storage.load_once(key)
