from collections.abc import Mapping

import msgspec


def encode_sse_data(data: Mapping[str, object]) -> str:
    """Emit one compact UTF-8 JSON event, escaping newlines inside values."""
    return f"data: {msgspec.json.encode(data).decode()}\n\n"
