from __future__ import annotations

import os
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from dify_app import DifyApp


def configure_timezone() -> None:
    """Force the process timezone to UTC without requiring a Flask application.

    Preconditions: none.
    Postconditions: ``TZ`` is set to ``UTC`` and ``time.tzset()`` has run when
    supported by the platform.
    """
    os.environ["TZ"] = "UTC"
    # windows platform not support tzset
    if hasattr(time, "tzset"):
        time.tzset()


def init_app(app: DifyApp) -> None:
    """Configure the process timezone during Flask application startup.

    Preconditions: ``app`` is a ``DifyApp`` instance.
    Postconditions: delegates to ``configure_timezone()``.
    """
    configure_timezone()
