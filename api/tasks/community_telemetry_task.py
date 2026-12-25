import logging
from typing import Protocol

from celery import shared_task
from sqlalchemy.orm import Session, sessionmaker

from core.db.session_factory import session_factory
from extensions.celery_beat import COMMUNITY_TELEMETRY_HEARTBEAT_TASK
from services.telemetry_service import CommunityTelemetryService

logger = logging.getLogger(__name__)


class HeartbeatReporter(Protocol):
    def __call__(self, *, session: Session) -> bool: ...


def _send_community_telemetry_heartbeat(
    *,
    session_maker: sessionmaker[Session],
    report_heartbeat: HeartbeatReporter = CommunityTelemetryService.report_heartbeat,
) -> None:
    with session_maker() as session:
        try:
            report_heartbeat(session=session)
        except Exception:
            logger.debug("Failed to process community telemetry heartbeat", exc_info=True)


@shared_task(name=COMMUNITY_TELEMETRY_HEARTBEAT_TASK.name, queue=COMMUNITY_TELEMETRY_HEARTBEAT_TASK.queue)
def send_community_telemetry_heartbeat() -> None:
    _send_community_telemetry_heartbeat(session_maker=session_factory.get_session_maker())
