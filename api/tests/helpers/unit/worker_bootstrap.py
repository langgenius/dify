"""Isolation for tests that execute the real worker startup extensions in-process."""

import logging
import os
import time
import warnings
from collections.abc import Generator
from contextlib import contextmanager


@contextmanager
def preserve_worker_bootstrap_state() -> Generator[None]:
    """Keep the caller's logging, timezone, and warning configuration intact.

    Worker startup owns process-wide settings in production. Tests must not
    let basicConfig(force=True) close pytest's existing capture handlers, or
    leave the worker's filters and configuration installed in the test runner.
    Scope this context to startup/test execution, not across pytest phases.
    """
    root = logging.root
    original_handlers = list(root.handlers)
    original_level = root.level
    sqlalchemy_logger = logging.getLogger("sqlalchemy.engine")
    original_sa_propagate = sqlalchemy_logger.propagate
    previous_tz = os.environ.get("TZ")
    original_warning_filters = list(warnings.filters)
    for handler in original_handlers:
        root.removeHandler(handler)

    try:
        with warnings.catch_warnings():
            yield
    finally:
        try:
            for handler in list(root.handlers):
                root.removeHandler(handler)
                if handler not in original_handlers:
                    handler.close()
        finally:
            for handler in original_handlers:
                root.addHandler(handler)
            root.setLevel(original_level)
            sqlalchemy_logger.propagate = original_sa_propagate
            if previous_tz is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = previous_tz
            if hasattr(time, "tzset"):
                time.tzset()

        # Assert the complete restoration after every real bootstrap.
        assert root.handlers == original_handlers
        assert root.level == original_level
        assert sqlalchemy_logger.propagate == original_sa_propagate
        assert os.environ.get("TZ") == previous_tz
        assert warnings.filters == original_warning_filters
