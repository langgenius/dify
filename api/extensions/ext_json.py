from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import Any, override
from uuid import UUID

import meteorjson
from flask.json.provider import JSONProvider

from dify_app import DifyApp
from libs import json_codec


def _default(value: Any) -> str:
    if isinstance(value, Decimal | UUID):
        return str(value)
    if isinstance(value, datetime) and value.tzinfo is None:
        return value.replace(tzinfo=UTC).isoformat()
    if isinstance(value, date | time):
        return value.isoformat()
    if hasattr(value, "__html__"):
        return str(value.__html__())
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


class ApiJSONProvider(JSONProvider):
    @override
    def dumps(self, obj: Any, **kwargs: Any) -> str:
        default = kwargs.get("default") or _default
        return json_codec.dumps(obj, default=default, option=meteorjson.OPT_NAIVE_UTC).decode()

    @override
    def loads(self, s: str | bytes, **kwargs: Any) -> Any:
        return json_codec.loads(s)


def init_app(app: DifyApp):
    app.json = ApiJSONProvider(app)
