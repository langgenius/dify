"""Bind the deployment's run-start recorder at trusted production boundaries.

Invariant:
- Unwired runtimes (for example, unit tests without ``init_app`` or deployments
  with ``ENABLE_APP_RUN_RECENCY=False``) bind ``None`` and remain inert.
"""

from collections.abc import Generator
from contextlib import contextmanager

from flask import current_app, has_app_context

from context.app_run_start import bind_run_start_recorder

RUN_START_RECORDER = "app_run_start_recorder"


@contextmanager
def observe_production_starts(enabled: bool = True) -> Generator[None]:
    """Bind the app's registered recorder when ``enabled`` is True and Flask context exists.

    Precondition: ``enabled`` is derived strictly from trusted server-side
    provenance (never from user input).
    Postcondition: Restores the previous recorder binding on exit or error.
    """
    recorder = current_app.extensions.get(RUN_START_RECORDER) if enabled and has_app_context() else None
    with bind_run_start_recorder(recorder):
        yield
