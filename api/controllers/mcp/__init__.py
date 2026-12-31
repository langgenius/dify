from types import ModuleType

from flask import Blueprint
from flask_restx import Namespace

from libs.external_api import ExternalApi

bp = Blueprint("mcp", __name__, url_prefix="/mcp")
# Canonical URLs of MCP sign-in and the knowledge server; `bp` keeps their original URLs as aliases.
# Registered whether or not the openapi surface is on.
shared_bp = Blueprint("mcp_shared", __name__, url_prefix="/openapi/v1")

api = ExternalApi(
    bp,
    version="1.0",
    title="MCP API",
    description="API for Model Context Protocol operations",
)

mcp_ns = Namespace("mcp", description="MCP operations", path="/")
workspace_mcp_ns = Namespace("workspace-mcp", description="Workspace-level MCP operations", path="/")


def _register_controllers() -> tuple[ModuleType, ...]:
    """Load route modules after their namespaces and schema models exist."""

    from . import knowledge_agent, mcp, oauth, workspace_mcp

    return (knowledge_agent, mcp, oauth, workspace_mcp)


(knowledge_agent, mcp, oauth, workspace_mcp) = _register_controllers()

api.add_namespace(mcp_ns)
api.add_namespace(workspace_mcp_ns)

__all__ = [
    "api",
    "bp",
    "knowledge_agent",
    "mcp",
    "mcp_ns",
    "oauth",
    "shared_bp",
    "workspace_mcp",
    "workspace_mcp_ns",
]
