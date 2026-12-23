"""Load workspace-scoped API tool provider rows for runtime credential resolution."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from models.tools import ApiToolProvider


def load_api_tool_provider(
    session: Session,
    tenant_id: str,
    credential_id: str,
) -> ApiToolProvider | None:
    """Return the API tool provider row matching the workspace and credential id."""
    return session.execute(
        select(ApiToolProvider).where(
            ApiToolProvider.id == credential_id,
            ApiToolProvider.tenant_id == tenant_id,
        )
    ).scalar_one_or_none()
