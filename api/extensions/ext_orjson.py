from typing import Any, override

import msgspec
from flask_orjson import OrjsonProvider

from dify_app import DifyApp


class ApiJSONProvider(OrjsonProvider):
    @override
    def loads(self, s: str | bytes, **kwargs: Any) -> Any:
        # Avoid orjson's process-wide key cache (CVE-2026-111182).
        try:
            return msgspec.json.decode(s)
        except RecursionError as exc:
            raise ValueError("JSON nesting limit exceeded") from exc


def init_app(app: DifyApp):
    app.json = ApiJSONProvider(app)
