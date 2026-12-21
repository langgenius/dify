from typing import Any, override

import msgspec
from flask.json.provider import JSONProvider

from dify_app import DifyApp


def _encode_html(value: Any) -> str:
    if hasattr(value, "__html__"):
        return str(value.__html__())
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


class ApiJSONProvider(JSONProvider):
    @override
    def dumps(self, obj: Any, **kwargs: Any) -> str:
        return msgspec.json.encode(obj, enc_hook=kwargs.get("default") or _encode_html).decode()

    @override
    def loads(self, s: str | bytes, **kwargs: Any) -> Any:
        try:
            return msgspec.json.decode(s)
        except RecursionError as exc:
            raise ValueError("JSON nesting limit exceeded") from exc


def init_app(app: DifyApp):
    app.json = ApiJSONProvider(app)
