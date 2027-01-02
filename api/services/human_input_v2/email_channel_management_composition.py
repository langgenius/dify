"""Production composition for Human Input Email Channel management."""

from core.db.session_factory import get_session_maker
from services.human_input_v2.email_channel_management_service import HumanInputEmailChannelManagementService
from services.human_input_v2.resend_channel import ResendProviderGateway


def build_human_input_email_channel_management_service() -> HumanInputEmailChannelManagementService:
    operation_sessions = get_session_maker()
    return HumanInputEmailChannelManagementService(
        ResendProviderGateway(),
        session_factory=operation_sessions,
    )


__all__ = ["build_human_input_email_channel_management_service"]
