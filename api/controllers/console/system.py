from pydantic import BaseModel, Field

from controllers.fastopenapi import console_router
from extensions.ext_application_services import application_services


class PingResponse(BaseModel):
    result: str = Field(description="Health check result", examples=["pong"])


class VersionQuery(BaseModel):
    current_version: str = Field(..., description="Current application version")


class VersionResponse(BaseModel):
    version: str = Field(description="Latest version number")
    release_notes: str = Field(description="Release notes for latest version")


@console_router.get(
    "/ping",
    response_model=PingResponse,
    tags=["console"],
)
def ping() -> PingResponse:
    """Health check endpoint for connection testing."""
    return PingResponse(result="pong")


@console_router.get(
    "/version",
    response_model=VersionResponse,
    tags=["console"],
)
def check_version_update(query: VersionQuery) -> VersionResponse:
    """Check for application version updates."""
    result = application_services().versions.check(query.current_version)
    return VersionResponse(version=result.version, release_notes=result.release_notes)
