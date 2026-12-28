"""Load one of the API's Celery entrypoints with the project dependencies alone.

CI runs this in an environment from ``uv sync --no-default-groups --no-dev``, which installs
only what ``[project].dependencies`` brings in. Every other job installs the default groups
too (every vector store, trace provider and storage backend), so an import that only those
groups or ``dev`` satisfy would pass everywhere else and fail in a slimmer deployment.

Each entrypoint picks its worker application factory before Dify initializes, so a process
loads one of them: ``python -m dev.check_minimal_install celery_entrypoint``, then again with
``external_agent_celery_entrypoint``. ``celery_entrypoint`` creates the Flask app as well.
"""

import importlib
import sys

entrypoint = importlib.import_module(sys.argv[1])
# Workers import their task modules when they start, not when the entrypoint is imported.
entrypoint.celery.loader.import_default_modules()
