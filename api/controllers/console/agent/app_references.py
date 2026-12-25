"""Shared response contract for direct Call agents usage."""

from fields.base import ResponseModel


class AgentAppReferenceResponse(ResponseModel):
    agent_id: str
    app_id: str
    app_name: str
    app_icon_type: str | None = None
    app_icon: str | None = None
    app_icon_background: str | None = None
    app_updated_at: int | None = None
