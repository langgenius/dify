"""Tool provider credentials (API key) and the tools a workspace can use. OAuth credentials need the console."""

from __future__ import annotations

from collections.abc import Callable, Collection, Generator, Mapping, Sequence
from contextlib import contextmanager
from http import HTTPStatus
from typing import Any, Final

from flask_restx import Resource
from werkzeug.exceptions import BadRequest

from configs import dify_config
from constants.personal_access_token import PersonalAccessTokenPolicy
from controllers.common.fields import SimpleResultResponse
from controllers.common.rbac import RBACPermission
from controllers.openapi import openapi_ns
from controllers.openapi._contract import Effect, Example, Kind, endpoint, op_of
from controllers.openapi._errors import CredentialNotFound, CredentialOAuthOnly, ProviderNotFound, ToolNotFound
from controllers.openapi._i18n import localized
from controllers.openapi._models import (
    CredentialFormField,
    CredentialRef,
    CredentialWriteResponse,
    Hint,
    ToolBriefRow,
    ToolCredentialCreatePayload,
    ToolCredentialUpdatePayload,
    ToolDetailResponse,
    ToolInputRow,
    ToolInputValue,
    ToolListQuery,
    ToolListResponse,
    ToolNodeTemplate,
    ToolOutputRow,
    ToolParameterRow,
    ToolProviderDetailResponse,
    ToolRow,
    ToolStep,
)
from controllers.openapi._search import matches
from controllers.openapi.auth.context import Context
from controllers.openapi.auth.requirements import ADMIN_ROLES, WORKSPACE_READ_GUARDS, workspace_write_guards
from core.entities.provider_entities import ProviderConfig
from core.helper.marketplace import MarketplaceSearchUnavailableError, search_plugins
from core.plugin.entities.plugin import PluginCategory
from core.plugin.entities.plugin_daemon import CredentialType
from core.tools.__base.tool import ToolParameter
from core.tools.builtin_tool.provider import BuiltinToolProviderController
from core.tools.entities.api_entities import ToolApiEntity, ToolProviderApiEntity, ToolProviderCredentialApiEntity
from core.tools.errors import ToolProviderNotFoundError
from core.tools.plugin_tool.provider import PluginToolProviderController
from core.tools.tool_manager import ToolManager
from extensions.ext_application_services import application_services
from services.tools.builtin_tools_manage_service import BuiltinToolManageService
from services.tools.workflow_tool_lookup import (
    ToolInputPlace,
    ToolSource,
    list_tool_providers,
    providers_named,
    step_provider_id,
)
from services.workflow.step_outputs import STANDARD_TOOL_OUTPUTS, OutputStatus, output_status

_PROVIDER_EXAMPLE: Final = "langgenius/tavily/tavily"
# As the canvas types them (web/app/components/workflow/constants.ts, TOOL_OUTPUT_STRUCT).
_STANDARD_OUTPUTS: Final = (("text", "string"), ("files", "array[file]"), ("json", "array[object]"))
_SUGGESTED_PLUGINS: Final = 3
# A workspace that cannot reach the marketplace still gets its answer soon.
_SUGGESTION_TIMEOUT: Final = 5.0
_ToolProviderController = BuiltinToolProviderController | PluginToolProviderController
_PROVIDER_PATH: Final = "/workspaces/<string:workspace_id>/tool-providers/<path:provider>"


def _form(schemas: Sequence[ProviderConfig], language: str | None) -> list[CredentialFormField]:
    return [
        CredentialFormField.of(
            name=field.name,
            type=field.type,
            required=field.required,
            label=field.label,
            placeholder=field.placeholder,
            options=field.options,
            language=language,
        )
        for field in schemas
    ]


@contextmanager
def _provider_not_found_errors() -> Generator[None]:
    try:
        yield
    except ToolProviderNotFoundError as error:
        raise ProviderNotFound(str(error)) from error


@contextmanager
def _credential_write_errors() -> Generator[None]:
    """Maps what the builtin tool service raises for a credential write; it wraps every failure, a rejected key
    included, in a ValueError."""
    try:
        yield
    except ValueError as error:
        raise BadRequest(str(error)) from error


def _controller(workspace_id: str, provider: str) -> _ToolProviderController:
    with _provider_not_found_errors():
        return ToolManager.get_builtin_provider(provider, workspace_id)


def _api_key_supported(controller: _ToolProviderController) -> bool:
    return CredentialType.API_KEY in controller.get_supported_credential_types()


def _credentials(ctx: Context, provider: str) -> list[ToolProviderCredentialApiEntity]:
    with _provider_not_found_errors():
        return BuiltinToolManageService.get_builtin_tool_provider_credentials(
            tenant_id=ctx.workspace.id,
            provider_name=provider,
            user=ctx.account,
            credential_query=application_services().credential_queries,
        )


def _visible_credential(ctx: Context, provider: str, credential_id: str) -> ToolProviderCredentialApiEntity:
    for credential in _credentials(ctx, provider):
        if credential.id == credential_id:
            return credential
    raise CredentialNotFound()


def _write_response(ctx: Context, provider: str, credential_id: str) -> CredentialWriteResponse:
    credential = _visible_credential(ctx, provider, credential_id)
    return CredentialWriteResponse(id=credential.id, name=credential.name, active=credential.is_default)


def _inputs(parameters: Sequence[ToolParameter], form: ToolParameter.ToolParameterForm) -> dict[str, ToolInputValue]:
    return {p.name: ToolInputValue(value=p.default) for p in parameters if p.form == form}


def _parameter_row(parameter: ToolParameter, language: str | None) -> ToolParameterRow:
    return ToolParameterRow(
        name=parameter.name,
        label=localized(parameter.label, language),
        type=str(parameter.type),
        form=str(parameter.form),
        required=parameter.required,
        default=parameter.default,
        options=[option.value for option in parameter.options],
        min=parameter.min,
        max=parameter.max,
        llm_description=parameter.llm_description,
    )


def brief_tool_row(provider: ToolProviderApiEntity, tool: ToolApiEntity, language: str | None) -> ToolBriefRow:
    return ToolBriefRow(
        provider=provider.id,
        provider_type=str(provider.type),
        provider_label=localized(provider.label, language),
        configured=provider.is_team_authorization,
        name=tool.name,
        label=localized(tool.label, language) or tool.name,
        description=localized(tool.description, language),
    )


def _step_identity(provider: ToolProviderApiEntity, row: ToolBriefRow) -> dict[str, Any]:
    return {
        "title": row.label,
        "provider_type": row.provider_type,
        "provider_id": step_provider_id(provider),
        "provider_name": provider.name,
        "plugin_id": provider.plugin_id or None,
        "plugin_unique_identifier": provider.plugin_unique_identifier or None,
        "tool_name": row.name,
        "tool_label": row.label,
    }


def tool_row(provider: ToolProviderApiEntity, tool: ToolApiEntity, language: str | None) -> ToolRow:
    parameters = tool.parameters or []
    brief = brief_tool_row(provider, tool, language)
    return ToolRow(
        **dict(brief),
        parameters=[_parameter_row(p, language) for p in parameters],
        node_data=ToolNodeTemplate(
            **_step_identity(provider, brief),
            tool_parameters=_inputs(parameters, ToolParameter.ToolParameterForm.LLM),
            tool_configurations=_inputs(parameters, ToolParameter.ToolParameterForm.FORM),
        ),
    )


def tool_rows[Row: ToolBriefRow](
    providers: Collection[ToolProviderApiEntity],
    *,
    words: str,
    provider: str | None,
    language: str | None,
    row_of: Callable[[ToolProviderApiEntity, ToolApiEntity, str | None], Row],
) -> list[Row]:
    named = providers_named(providers, provider) if provider is not None else providers
    rows = [row_of(p, tool, language) for p in named for tool in p.tools]
    rows = [r for r in rows if matches(words, r.name, r.label, r.provider, r.provider_label)]
    return sorted(rows, key=lambda r: (r.provider, r.name))


def _one_line_row(provider: ToolProviderApiEntity, tool: ToolApiEntity, language: str | None) -> ToolBriefRow:
    row = brief_tool_row(provider, tool, language)
    first_line = next(iter((row.description or "").strip().splitlines()), None)
    return row.model_copy(update={"description": first_line})


def _setup_hint(ctx: Context, provider: str) -> Hint:
    return Hint(
        summary="Set up this provider to use its tools",
        op=op_of(ToolProviderApi.get),
        input={"workspace_id": ctx.workspace.id, "provider": provider},
    )


def _needs_setup(row: ToolBriefRow) -> bool:
    return not row.configured and row.provider_type == ToolSource.BUILTIN


@openapi_ns.route("/workspaces/<string:workspace_id>/tools")
class ToolsApi(Resource):
    @endpoint(
        op="get.tool",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.LIST,
        summary="Tools a workflow can call here, each with a ready tool node data",
        examples=(
            Example(title="Find GitHub tools", input={"query": "github"}),
            Example(title="Workflows published as tools", input={"provider_type": "workflow"}),
        ),
        requirements=WORKSPACE_READ_GUARDS,
        query=ToolListQuery,
        returns=(HTTPStatus.OK, ToolListResponse, "Tools"),
    )
    def get(self, ctx: Context, workspace_id: str, *, query: ToolListQuery):
        sources = [query.provider_type] if query.provider_type else list(ToolSource)
        providers = list_tool_providers(account_id=ctx.account.id, workspace_id=ctx.workspace.id, sources=sources)
        rows = tool_rows(
            providers,
            words=query.query,
            provider=query.provider,
            language=ctx.account.interface_language,
            row_of=_one_line_row if query.brief else tool_row,
        )
        page = ToolListResponse.page_of(rows, query=query)
        page.hints = [
            _setup_hint(ctx, provider) for provider in sorted({r.provider for r in page.data if _needs_setup(r)})
        ]
        words = query.query or query.provider
        if not rows and words:
            page.hints = _marketplace_hints(ctx, words)
        return page


def _find_tool(
    providers: Collection[ToolProviderApiEntity], *, provider: str, name: str
) -> tuple[ToolProviderApiEntity, ToolApiEntity] | None:
    """The one tool these names stand for; None when no such provider is here.

    Raises ToolNotFound when the provider is here without the tool, and BadRequest when a short provider name leaves
    several tools to choose from.
    """
    named = providers_named(providers, provider)
    found = [(p, tool) for p in named for tool in p.tools if tool.name == name]
    if len(found) > 1:
        ids = ", ".join(sorted(p.id for p, _ in found))
        raise BadRequest(f"Several providers called {provider!r} have a tool {name!r}; pass one of these ids: {ids}")
    if named and not found:
        names = ", ".join(sorted(tool.name for p in named for tool in p.tools)) or "none"
        raise ToolNotFound(f"Provider {provider!r} has no tool {name!r}. Its tools: {names}.")
    return found[0] if found else None


def _ready_step(provider: ToolProviderApiEntity, tool: ToolApiEntity, row: ToolBriefRow) -> ToolStep:
    """A step that runs once its null values are set.

    An optional input without a default is left out: a step that carries it empty passes the tool the text ``None``.
    """
    inputs = {
        place: {
            p.name: ToolInputValue(value=p.default)
            for p in tool.parameters or []
            if p.form == place.form and (p.required or p.default is not None)
        }
        for place in ToolInputPlace
    }
    return ToolStep(
        **_step_identity(provider, row),
        tool_parameters=inputs[ToolInputPlace.PARAMETERS],
        tool_configurations=inputs[ToolInputPlace.CONFIGURATIONS],
        output_schema=dict(tool.output_schema),
    )


def _input_rows(tool: ToolApiEntity, language: str | None) -> list[ToolInputRow]:
    return [
        ToolInputRow(
            name=p.name,
            label=localized(p.label, language),
            description=p.llm_description or localized(p.human_description, language),
            type=str(p.type),
            required=p.required,
            default=p.default,
            options=[option.value for option in p.options],
            min=p.min,
            max=p.max,
            set_in=place,
        )
        for p in tool.parameters or []
        if (place := ToolInputPlace.of(p)) is not None
    ]


def _text(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _output_rows(step: ToolStep) -> list[ToolOutputRow]:
    """What a later step can read: the outputs every tool gives, then those this tool declares."""
    rows = [ToolOutputRow(name=name, type=kind, description=None, schema_=None) for name, kind in _STANDARD_OUTPUTS]
    declared = step.output_schema.get("properties")
    data = step.model_dump()
    for name, schema in declared.items() if isinstance(declared, Mapping) else ():
        given = output_status(data, name) is OutputStatus.GIVEN
        if given and name not in STANDARD_TOOL_OUTPUTS and isinstance(schema, Mapping):
            kind, description = _text(schema.get("type")), _text(schema.get("description"))
            rows.append(ToolOutputRow(name=name, type=kind, description=description, schema_=dict(schema)))
    return rows


def _marketplace_hints(ctx: Context, words: str) -> list[Hint]:
    """The marketplace search to run for ``words``; none on a server without a marketplace."""
    # `plugins` imports this module for its provider hints.
    from controllers.openapi.plugins import MarketplacePluginsApi

    if not dify_config.MARKETPLACE_ENABLED:
        return []
    return [
        Hint(
            summary="Nothing installed matches; search the marketplace",
            op=op_of(MarketplacePluginsApi.get),
            input={"workspace_id": ctx.workspace.id, "query": words, "category": PluginCategory.Tool.value},
        )
    ]


def _install_hints(ctx: Context, provider: str) -> list[Hint]:
    """Marketplace plugins to install for ``provider``; without an answer from it, the search to try later."""
    from controllers.openapi.plugins import PluginInstallApi

    if not dify_config.MARKETPLACE_ENABLED:
        return []
    words = provider.rpartition("/")[2]
    try:
        page = search_plugins(
            query=words,
            category=PluginCategory.Tool.value,
            page=1,
            page_size=_SUGGESTED_PLUGINS,
            timeout=_SUGGESTION_TIMEOUT,
        )
    except MarketplaceSearchUnavailableError:
        return _marketplace_hints(ctx, words)
    return [
        Hint(
            summary=f"Not installed here: {plugin.plugin_id}. Install it if the user agrees",
            op=op_of(PluginInstallApi.post),
            input={"workspace_id": ctx.workspace.id, "identifiers": [plugin.latest_package_identifier]},
        )
        for plugin in page.plugins
    ]


@openapi_ns.route(f"{_PROVIDER_PATH}/tools/<string:name>")
class ToolApi(Resource):
    @endpoint(
        op="describe.tool",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        summary="One tool: its inputs, its outputs, and a ready step to put in an app",
        examples=(Example(title="Tavily search", input={"provider": "tavily", "name": "tavily_search"}),),
        requirements=WORKSPACE_READ_GUARDS,
        returns=(HTTPStatus.OK, ToolDetailResponse, "Tool"),
    )
    def get(self, ctx: Context, workspace_id: str, provider: str, name: str):
        providers = list_tool_providers(account_id=ctx.account.id, workspace_id=ctx.workspace.id)
        found = _find_tool(providers, provider=provider, name=name)
        if found is None:
            raise ToolNotFound(
                f"No tool provider called {provider!r} is installed here.", hints=_install_hints(ctx, provider)
            )
        language = ctx.account.interface_language
        row = brief_tool_row(*found, language)
        step = _ready_step(*found, row)
        return ToolDetailResponse(
            **dict(row),
            inputs=_input_rows(found[1], language),
            outputs=_output_rows(step),
            step=step,
            hints=[_setup_hint(ctx, row.provider)] if _needs_setup(row) else [],
        )


@openapi_ns.route(_PROVIDER_PATH)
class ToolProviderApi(Resource):
    @endpoint(
        op="describe.tool_provider",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        summary="One tool provider with its API-key form and saved credentials (names only)",
        examples=(Example(title="Tavily", input={"provider": _PROVIDER_EXAMPLE}),),
        requirements=WORKSPACE_READ_GUARDS,
        returns=(HTTPStatus.OK, ToolProviderDetailResponse, "Tool provider"),
    )
    def get(self, ctx: Context, workspace_id: str, provider: str):
        controller = _controller(ctx.workspace.id, provider)
        language = ctx.account.interface_language
        api_key = _api_key_supported(controller)
        form = _form(controller.get_credentials_schema_by_type(CredentialType.API_KEY), language) if api_key else []
        saved = _credentials(ctx, provider)
        configured = (
            not controller.need_credentials
            or BuiltinToolManageService.get_builtin_provider(provider, ctx.workspace.id) is not None
        )
        default = next((c for c in saved if c.is_default), None)
        hints = (
            [
                Hint(
                    summary="Ask the user for these values, then save them",
                    op=op_of(ToolProviderCredentialsApi.post),
                    input={"workspace_id": ctx.workspace.id, "provider": provider, "credentials": None},
                    form=[field.model_dump() for field in form],
                )
            ]
            if api_key and form and not configured
            else []
        )
        hints.append(
            Hint(
                summary="List its tools",
                op=op_of(ToolsApi.get),
                input={"workspace_id": ctx.workspace.id, "provider": provider},
            )
        )
        return ToolProviderDetailResponse(
            provider=provider,
            label=localized(controller.entity.identity.label, language),
            configured=configured,
            credential_types=[str(t) for t in controller.get_supported_credential_types()],
            credential_form=form,
            credentials=[CredentialRef(id=c.id, name=c.name) for c in saved],
            default_credential=CredentialRef(id=default.id, name=default.name) if default else None,
            hints=hints,
        )


@openapi_ns.route(f"{_PROVIDER_PATH}/credentials")
class ToolProviderCredentialsApi(Resource):
    @endpoint(
        op="create.tool_provider.credential",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        summary="Save an API-key credential for a tool provider; the provider checks it first",
        examples=(
            Example(
                title="Save a Tavily key (pass credentials with @-)",
                input={"provider": _PROVIDER_EXAMPLE, "credentials": {"tavily_api_key": "<from the user>"}},
            ),
        ),
        requirements=workspace_write_guards(RBACPermission.CREDENTIAL_CREATE, roles=ADMIN_ROLES),
        body=ToolCredentialCreatePayload,
        returns=(HTTPStatus.CREATED, CredentialWriteResponse, "Credential saved"),
    )
    def post(self, ctx: Context, workspace_id: str, provider: str, *, body: ToolCredentialCreatePayload):
        if not _api_key_supported(_controller(ctx.workspace.id, provider)):
            raise CredentialOAuthOnly()
        with _credential_write_errors():
            saved = BuiltinToolManageService.add_builtin_tool_provider(
                user_id=ctx.account.id,
                tenant_id=ctx.workspace.id,
                provider=provider,
                credentials=body.credentials,
                name=body.name,
                api_type=CredentialType.API_KEY,
            )
        return _write_response(ctx, provider, saved["id"]), HTTPStatus.CREATED


@openapi_ns.route(f"{_PROVIDER_PATH}/credentials/<string:credential_id>")
class ToolProviderCredentialApi(Resource):
    @endpoint(
        op="set.tool_provider.credential",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        summary="Replace a saved tool provider credential",
        examples=(
            Example(
                title="Rotate the key",
                input={
                    "provider": _PROVIDER_EXAMPLE,
                    "credential_id": "<credential_id>",
                    "credentials": {"tavily_api_key": "<from the user>"},
                },
            ),
        ),
        requirements=workspace_write_guards(RBACPermission.CREDENTIAL_MANAGE, roles=ADMIN_ROLES),
        body=ToolCredentialUpdatePayload,
        returns=(HTTPStatus.OK, CredentialWriteResponse, "Credential replaced"),
    )
    def patch(
        self, ctx: Context, workspace_id: str, provider: str, credential_id: str, *, body: ToolCredentialUpdatePayload
    ):
        if _visible_credential(ctx, provider, credential_id).credential_type != CredentialType.API_KEY:
            raise CredentialOAuthOnly()
        with _credential_write_errors():
            BuiltinToolManageService.update_builtin_tool_provider(
                user_id=ctx.account.id,
                tenant_id=ctx.workspace.id,
                provider=provider,
                credential_id=credential_id,
                credentials=body.credentials,
                name=body.name,
            )
        return _write_response(ctx, provider, credential_id)

    @endpoint(
        op="delete.tool_provider.credential",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        effect=Effect.DESTRUCTIVE,
        summary="Delete a saved tool provider credential",
        examples=(
            Example(
                title="Remove a key",
                input={"provider": _PROVIDER_EXAMPLE, "credential_id": "<credential_id>"},
            ),
        ),
        requirements=workspace_write_guards(RBACPermission.CREDENTIAL_MANAGE, roles=ADMIN_ROLES),
        returns=(HTTPStatus.OK, SimpleResultResponse, "Credential deleted"),
    )
    def delete(self, ctx: Context, workspace_id: str, provider: str, credential_id: str):
        """Delete a saved tool provider credential.

        Answers 404 when `credential_id` is not among the provider's saved
        credentials in this workspace.
        """
        _visible_credential(ctx, provider, credential_id)
        BuiltinToolManageService.delete_builtin_tool_provider(ctx.workspace.id, provider, credential_id)
        return SimpleResultResponse(result="success")
