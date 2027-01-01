"""Storage access for portable dataset icon bytes at the DSL export boundary."""

from extensions.ext_storage import storage


def load_dataset_icon_bytes(key: str) -> bytes | None:
    try:
        return storage.load_once(key)
    except (OSError, AttributeError):
        return None


def dataset_icon_object_exists(key: str) -> bool:
    try:
        return storage.exists(key)
    except (OSError, AttributeError):
        return False
