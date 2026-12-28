"""Channel management composition builders read through the shared session factory."""

from uuid import uuid4

from core.human_input_v2.shared import AccountId, TenantId, WorkspaceScope
from services.human_input_v2.email_channel_management_composition import (
    build_human_input_email_channel_management_service,
)
from services.human_input_v2.im_channel_service_composition import (
    build_deployment_im_channel_service,
    build_workspace_im_channel_service,
)


def test_workspace_im_channel_service_reads_through_the_session_factory() -> None:
    service = build_workspace_im_channel_service(TenantId(str(uuid4())), AccountId(str(uuid4())))

    assert service.get_current() is None


def test_deployment_im_channel_service_reads_through_the_session_factory() -> None:
    service = build_deployment_im_channel_service()

    assert service.get_current() is None


def test_email_channel_management_service_reads_through_the_session_factory() -> None:
    service = build_human_input_email_channel_management_service()

    assert service.get_current(WorkspaceScope(id=TenantId(str(uuid4())))) is None
