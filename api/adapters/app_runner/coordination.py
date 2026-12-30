"""Cross-replica stop signals. SQL owns intent; Redis only bounds polling cost and latency."""

import logging
from collections.abc import Callable

from extensions.ext_redis import redis_client

logger = logging.getLogger(__name__)


def acquire_sweep_slot() -> bool:
    """Throttle duplicate scans. Losing Redis only increases scans; SQL arbitrates settlement."""
    try:
        return bool(redis_client.set("app-runner:deadline-sweep:v1", "1", ex=10, nx=True))
    except Exception:
        return True


def _key(tenant_id: str, app_id: str, run_id: str, task_id: str) -> str:
    return f"app-runner:stop:v1:{tenant_id}:{app_id}:{run_id}:{task_id}"


def signal_stop(tenant_id: str, app_id: str, run_id: str, task_id: str) -> None:
    """Publish after committing the SQL stop request, even if the owner cannot be reached directly."""
    try:
        redis_client.setex(_key(tenant_id, app_id, run_id, task_id), 3600, "1")
    except Exception:
        logger.warning("Stop signal unavailable; runner will recheck SQL run_id=%s", run_id, exc_info=True)


def check_stop(tenant_id: str, app_id: str, run_id: str, task_id: str, lookup: Callable[[], bool]) -> bool:
    """A concurrent negative lookup must never replace a committed stop signal."""
    key = _key(tenant_id, app_id, run_id, task_id)
    try:
        cached = redis_client.get(key)
    except Exception:
        return lookup()
    if cached in (b"1", "1"):
        return True
    if cached in (b"0", "0"):
        return False
    requested = lookup()
    try:
        if requested:
            redis_client.setex(key, 3600, "1")
        else:
            redis_client.set(key, "0", ex=15, nx=True)
    except Exception:
        logger.debug("Unable to cache stop intent run_id=%s", run_id, exc_info=True)
    return requested
