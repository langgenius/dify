from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from dify_app import DifyApp


def configure_warnings() -> None:
    """Apply Dify's default warning filters without requiring a Flask application.

    Preconditions: none.
    Postconditions: ``ResourceWarning`` is ignored for the current interpreter.
    """
    import warnings

    warnings.simplefilter("ignore", ResourceWarning)


def init_app(app: DifyApp) -> None:
    """Apply warning filters during Flask application startup.

    Preconditions: ``app`` is a ``DifyApp`` instance.
    Postconditions: delegates to ``configure_warnings()``.
    """
    configure_warnings()
