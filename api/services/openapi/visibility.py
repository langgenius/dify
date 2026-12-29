"""Which apps an outside login sees on the /openapi/v1/* surface: those it can run.

An account builds apps too, so its own list also has the apps whose API is off.

The Service API (/v1/* app-key surface) does NOT use this helper — that
surface has its own per-request guard (``service_api_disabled``) wired
into the legacy ``validate_app_token`` decorator.
"""

from __future__ import annotations

from typing import Any

from models.model import App


def apply_openapi_gate(query: Any) -> Any:
    """Filter a SQLAlchemy Select/Query to apps visible on /openapi/v1/*.

    Works with both legacy ``Query.filter`` and 2.0-style ``Select.filter``
    (alias of ``.where``).
    """
    return query.filter(App.enable_api.is_(True))
