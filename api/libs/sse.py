from collections.abc import Mapping

from libs import json_codec


def encode_sse_data(data: Mapping[str, object]) -> str:
    """Emit one compact UTF-8 JSON event, escaping newlines inside values."""
    return f"data: {json_codec.dumps(data).decode()}\n\n"
