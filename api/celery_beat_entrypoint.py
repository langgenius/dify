"""Lightweight Celery Beat entrypoint that avoids booting the full Flask application.

Celery Beat only publishes periodic task messages to the broker according to
``beat_schedule`` and ``task_routes``; it never handles HTTP requests or
executes task bodies. Importing ``app.py`` pulls in Flask, blueprints,
repositories, application services, models, and heavy document/data libraries
(~650+ MiB RSS). This entrypoint configures process timezone, logging, warnings,
optional Celery Sentry reporting, and builds the broker-only Celery application
from the single source of truth in ``extensions.ext_celery`` /
``extensions.celery_beat``.
"""

from extensions.ext_celery import create_beat_celery_app
from extensions.ext_logging import configure_logging
from extensions.ext_sentry import configure_celery_sentry
from extensions.ext_timezone import configure_timezone
from extensions.ext_warnings import configure_warnings

configure_timezone()
configure_logging()
configure_warnings()
configure_celery_sentry()

celery = create_beat_celery_app()

__all__ = ["celery"]
