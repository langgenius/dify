from types import ModuleType

from flask import Blueprint
from flask_restx import Namespace

from controllers.common.errors import register_credential_refresh_error_handler
from libs.external_api import ExternalApi

bp = Blueprint("inner_api", __name__, url_prefix="/inner/api")

api = ExternalApi(
    bp,
    version="1.0",
    title="Inner API",
    description="Internal APIs for enterprise features, billing, knowledge retrieval, and plugin communication",
    authorizations={
        "InnerApiKey": {
            "type": "apiKey",
            "in": "header",
            "name": "X-Inner-Api-Key",
            "description": "INNER_API_KEY for enterprise callers; INNER_API_KEY_FOR_PLUGIN for plugin/agent callers.",
        }
    },
    security="InnerApiKey",
)
register_credential_refresh_error_handler(api)

# Create namespace
inner_api_ns = Namespace("inner_api", description="Internal API operations", path="/")


def _register_controllers() -> tuple[ModuleType, ...]:
    """Load route modules after their namespace exists."""

    from . import account, datasource_credentials, mail, model_credentials, runtime_credentials
    from .agent import calls, child_calls, files, knowledge, llm, runtime_usage, temporary_skills, tools, tracing
    from .app import app, dsl, file_grants
    from .knowledge import retrieval
    from .knowledge_fs import background, storage, texts, tidb_binding, vectors
    from .plugin import agent_config, plugin, skills
    from .workspace import workspace

    return (
        account,
        datasource_credentials,
        mail,
        model_credentials,
        runtime_credentials,
        calls,
        child_calls,
        temporary_skills,
        files,
        knowledge,
        llm,
        runtime_usage,
        tools,
        tracing,
        app,
        dsl,
        file_grants,
        retrieval,
        background,
        storage,
        texts,
        tidb_binding,
        vectors,
        agent_config,
        plugin,
        skills,
        workspace,
    )


(
    _account,
    _datasource_credentials,
    _mail,
    _model_credentials,
    _runtime_credentials,
    _agent_calls,
    _agent_child_calls,
    _agent_temporary_skills,
    _agent_files,
    _agent_knowledge,
    _agent_llm,
    _agent_runtime_usage,
    _agent_tools,
    _agent_tracing,
    _app_app,
    _app_dsl,
    _app_file_grants,
    _knowledge_retrieval,
    _knowledge_fs_background,
    _knowledge_fs_storage,
    _knowledge_fs_texts,
    _knowledge_fs_tidb_binding,
    _knowledge_fs_vectors,
    _agent_config,
    _plugin,
    _skills,
    _workspace,
) = _register_controllers()

api.add_namespace(inner_api_ns)

__all__ = [
    "_account",
    "_agent_calls",
    "_agent_child_calls",
    "_agent_config",
    "_agent_files",
    "_agent_knowledge",
    "_agent_llm",
    "_agent_runtime_usage",
    "_agent_temporary_skills",
    "_agent_tools",
    "_app_app",
    "_app_dsl",
    "_app_file_grants",
    "_datasource_credentials",
    "_knowledge_fs_background",
    "_knowledge_fs_storage",
    "_knowledge_fs_texts",
    "_knowledge_fs_tidb_binding",
    "_knowledge_fs_vectors",
    "_knowledge_retrieval",
    "_mail",
    "_model_credentials",
    "_plugin",
    "_runtime_credentials",
    "_skills",
    "_workspace",
    "api",
    "bp",
    "inner_api_ns",
]
