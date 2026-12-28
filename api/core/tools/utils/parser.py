import re
from collections.abc import Mapping
from copy import deepcopy
from json import dumps as json_dumps
from json import loads as json_loads
from json.decoder import JSONDecodeError
from typing import Any, TypedDict
from urllib.parse import unquote

from flask import has_request_context, request
from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator
from yaml import YAMLError, safe_load

from core.helper import ssrf_proxy
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_bundle import ApiToolBundle
from core.tools.entities.tool_entities import ApiProviderSchemaType, ToolParameter
from core.tools.errors import ToolApiSchemaError, ToolNotSupportedError, ToolProviderNotFoundError


class InterfaceDict(TypedDict):
    path: str
    method: str
    operation: dict[str, Any]


class OpenAPISpecDict(TypedDict):
    openapi: str
    info: dict[str, str]
    servers: list[dict[str, Any]]
    paths: dict[str, Any]
    components: dict[str, Any]


class _InputSchema(BaseModel):
    """Validate the Schema Object keywords used by tools, preserving other keywords for runtime.

    A missing attribute contributes no override. In particular, an explicit null
    default is distinct from a missing default.
    """

    model_config = ConfigDict(extra="allow", strict=True, hide_input_in_errors=True)

    ref: str | None = Field(default=None, alias="$ref")
    all_of: list["_InputSchema"] = Field(default_factory=list, alias="allOf")
    properties: dict[str, "_InputSchema"] | None = None
    required: list[str] = Field(default_factory=list)
    type: str | list[str] | None = None
    items: "_InputSchema | None" = None
    format: str | None = None
    description: str | None = None
    default: JsonValue = None

    @model_validator(mode="before")
    @classmethod
    def normalize_boolean_schema(cls, value: object) -> object:
        """Express OpenAPI 3.1 boolean schemas as equivalent objects for the tool runtime."""
        if isinstance(value, bool):
            return {} if value else {"not": {}}
        return value


class _SchemaResolver:
    def __init__(self, document: Mapping[str, object]) -> None:
        """Keep validated reference targets local to one import. Never modify the document."""
        self._document = document
        self._targets: dict[str, _InputSchema] = {}

    def _lookup(self, ref: str) -> _InputSchema | None:
        """Validate a local JSON pointer target on first use. Missing and external references stay unresolved."""
        if not ref.startswith("#/"):
            return None
        if ref not in self._targets:
            target: object = self._document
            for token in unquote(ref[2:]).split("/"):
                key = token.replace("~1", "/").replace("~0", "~")
                if not isinstance(target, Mapping) or key not in target:
                    return None
                target = target[key]
            self._targets[ref] = _InputSchema.model_validate(target)
        return self._targets[ref]

    def resolve(self, schema: _InputSchema) -> _InputSchema:
        """Flatten one level without mutating shared nodes. Local keywords precede references and allOf.

        Follow each reference once per field so cycles terminate and long chains need no recursion.
        """
        if schema.ref is None and not schema.all_of:
            return schema.model_copy()

        result = _InputSchema()
        required: dict[str, None] = {}
        pending = [schema]
        seen: set[str] = set()
        while pending:
            part = pending.pop()
            pending.extend(reversed(part.all_of))
            if part.ref is not None and part.ref not in seen:
                seen.add(part.ref)
                target = self._lookup(part.ref)
                if target is not None:
                    pending.append(target)
                elif result.ref is None:
                    result.ref = part.ref

            if part.properties is not None:
                if result.properties is None:
                    result.properties = {}
                for name, field in part.properties.items():
                    result.properties.setdefault(name, field)
            required.update(dict.fromkeys(part.required))
            if result.type is None and part.type is not None:
                result.type = part.type
            if result.items is None and part.items is not None:
                result.items = part.items
            if result.format is None and part.format is not None:
                result.format = part.format
            if result.description is None and part.description is not None:
                result.description = part.description
            if "default" not in result.model_fields_set and "default" in part.model_fields_set:
                result.default = part.default
            if result.model_extra is not None and part.model_extra:
                for key, value in part.model_extra.items():
                    result.model_extra.setdefault(key, value)

        if required:
            result.required = list(required)
        return result

    def resolve_field(self, schema: _InputSchema) -> _InputSchema:
        """Resolve a tool field and its immediate items for file detection. Leave nested object references intact."""
        field = self.resolve(schema)
        if field.items is not None:
            field.items = self.resolve(field.items)
        return field


class ApiBasedToolSchemaParser:
    @staticmethod
    def parse_openapi_to_tool_bundle(
        openapi: Mapping[str, Any], extra_info: dict[str, Any] | None = None, warning: dict[str, Any] | None = None
    ) -> list[ApiToolBundle]:
        """Build tool parameters and runtime operations from an OpenAPI document.

        Resolve input schemas on operation copies so shared components stay
        unchanged. Update the supplied metadata and warnings as before.
        Raise ToolProviderNotFoundError for a missing server and ValidationError
        for malformed input schemas used by an operation.
        """
        warning = warning if warning is not None else {}
        extra_info = extra_info if extra_info is not None else {}

        # set description to extra_info
        extra_info["description"] = openapi["info"].get("description", "")

        if len(openapi["servers"]) == 0:
            raise ToolProviderNotFoundError("No server found in the openapi yaml.")

        server = openapi["servers"][0]
        request_env = request.headers.get("X-Request-Env") if has_request_context() else None
        if request_env:
            matched_servers = [server for server in openapi["servers"] if server.get("env") == request_env]
            server = matched_servers[0] if matched_servers else server
        server_url = ApiBasedToolSchemaParser._resolve_server_url(server)

        # list all interfaces
        interfaces: list[InterfaceDict] = []
        for path, path_item in openapi["paths"].items():
            methods = ["get", "post", "put", "delete", "patch", "head", "options", "trace"]
            for method in methods:
                if method in path_item:
                    interfaces.append(
                        {
                            "path": path,
                            "method": method,
                            "operation": deepcopy(path_item[method]),
                        }
                    )

        # get all parameters
        resolver = _SchemaResolver(openapi)
        bundles = []
        for interface in interfaces:
            # convert parameters
            parameters = []
            if "parameters" in interface["operation"]:
                for i, parameter in enumerate(interface["operation"]["parameters"]):
                    if "$ref" in parameter:
                        root = openapi
                        reference = parameter["$ref"].split("/")[1:]
                        for ref in reference:
                            root = root[ref]
                        parameter = dict(root)
                        interface["operation"]["parameters"][i] = parameter
                    if "schema" in parameter:
                        field = resolver.resolve_field(_InputSchema.model_validate(parameter["schema"]))
                        parameter["schema"] = field.model_dump(by_alias=True, exclude_unset=True)
                    else:
                        field = _InputSchema()

                    description = parameter.get("description", field.description)
                    tool_parameter = ToolParameter(
                        name=parameter["name"],
                        label=I18nObject(en_US=parameter["name"], zh_Hans=parameter["name"]),
                        human_description=I18nObject(en_US=description or "", zh_Hans=description or ""),
                        type=ToolParameter.ToolParameterType.STRING,
                        required=parameter.get("required", False),
                        form=ToolParameter.ToolParameterForm.LLM,
                        llm_description=description,
                        default=ApiBasedToolSchemaParser._sanitize_default_value(field.default),
                        placeholder=I18nObject(en_US=description or "", zh_Hans=description or ""),
                    )

                    # check if there is a type
                    typ = ApiBasedToolSchemaParser._get_tool_parameter_type(parameter)
                    if typ:
                        tool_parameter.type = typ

                    parameters.append(tool_parameter)
            # create tool bundle
            # check if there is a request body
            if "requestBody" in interface["operation"]:
                request_body = interface["operation"]["requestBody"]
                if "content" in request_body:
                    for content in request_body["content"].values():
                        if "schema" in content:
                            body = resolver.resolve(_InputSchema.model_validate(content["schema"]))
                            if body.properties:
                                body.properties = {
                                    name: resolver.resolve_field(prop) for name, prop in body.properties.items()
                                }
                            body_schema = body.model_dump(by_alias=True, exclude_unset=True)
                            content["schema"] = body_schema
                            for name, prop in (body.properties or {}).items():
                                description = prop.description or ""
                                tool = ToolParameter(
                                    name=name,
                                    label=I18nObject(en_US=name, zh_Hans=name),
                                    human_description=I18nObject(en_US=description, zh_Hans=description),
                                    type=ToolParameter.ToolParameterType.STRING,
                                    required=name in body.required,
                                    form=ToolParameter.ToolParameterForm.LLM,
                                    llm_description=description,
                                    default=ApiBasedToolSchemaParser._sanitize_default_value(prop.default),
                                    placeholder=I18nObject(en_US=description, zh_Hans=description),
                                )
                                typ = ApiBasedToolSchemaParser._get_tool_parameter_type(body_schema["properties"][name])
                                if typ:
                                    tool.type = typ

                                parameters.append(tool)

            # check if parameters is duplicated
            parameters_count = {}
            for parameter in parameters:
                if parameter.name not in parameters_count:
                    parameters_count[parameter.name] = 0
                parameters_count[parameter.name] += 1
            for name, count in parameters_count.items():
                if count > 1:
                    warning["duplicated_parameter"] = f"Parameter {name} is duplicated."

            # check if there is a operation id, use $path_$method as operation id if not
            if "operationId" not in interface["operation"]:
                # remove special characters like / to ensure the operation id is valid ^[a-zA-Z0-9_-]{1,64}$
                path = interface["path"]
                if interface["path"].startswith("/"):
                    path = interface["path"][1:]
                # remove special characters like / to ensure the operation id is valid ^[a-zA-Z0-9_-]{1,64}$
                path = re.sub(r"[^a-zA-Z0-9_-]", "", path)
                if not path:
                    path = "<root>"

                interface["operation"]["operationId"] = f"{path}_{interface['method']}"

            bundles.append(
                ApiToolBundle(
                    server_url=server_url.rstrip("/") + interface["path"],
                    method=interface["method"],
                    summary=interface["operation"]["description"]
                    if "description" in interface["operation"]
                    else interface["operation"].get("summary", None),
                    operation_id=interface["operation"]["operationId"],
                    parameters=parameters,
                    author="",
                    icon=None,
                    openapi=interface["operation"],
                )
            )

        return bundles

    @staticmethod
    def _resolve_server_url(server: Mapping[str, Any]) -> str:
        """
        Return the server URL with its server variables replaced by their default values.

        OpenAPI 3 server URLs can contain variables, e.g. ``https://{region}.example.com/{version}``.
        Each variable in ``server["variables"]`` has a required ``default`` that is used when the
        caller does not supply a value. A variable without a ``default`` is left in the URL.
        """
        url = str(server["url"])
        variables = server.get("variables") or {}
        if not isinstance(variables, Mapping):
            return url
        for name, variable in variables.items():
            if isinstance(variable, Mapping) and "default" in variable:
                url = url.replace(f"{{{name}}}", str(variable["default"]))
        return url

    @staticmethod
    def _sanitize_default_value(value):
        """
        Sanitize default values for PluginParameter compatibility.
        Complex types (list, dict) are converted to None to avoid validation errors.

        Args:
            value: The default value from OpenAPI schema

        Returns:
            None for complex types (list, dict), otherwise the original value
        """
        if isinstance(value, (list, dict)):
            return None
        return value

    @staticmethod
    def _get_tool_parameter_type(parameter: dict[str, Any]) -> ToolParameter.ToolParameterType | None:
        parameter = parameter or {}
        typ: str | list[str] | None = None
        if parameter.get("format") == "binary":
            return ToolParameter.ToolParameterType.FILE

        if "type" in parameter:
            typ = parameter["type"]
        elif "schema" in parameter and "type" in parameter["schema"]:
            typ = parameter["schema"]["type"]

        if isinstance(typ, list):
            # OpenAPI 3.1 expresses nullable types as unions, e.g.
            # ["integer", "null"]. Use the first non-null member.
            typ = next((item for item in typ if item != "null"), None)

        if typ in {"integer", "number"}:
            return ToolParameter.ToolParameterType.NUMBER
        elif typ == "boolean":
            return ToolParameter.ToolParameterType.BOOLEAN
        elif typ == "string":
            return ToolParameter.ToolParameterType.STRING
        elif typ == "array":
            items = parameter.get("items") or parameter.get("schema", {}).get("items")
            if items and items.get("format") == "binary":
                return ToolParameter.ToolParameterType.FILES
            else:
                # For regular arrays, return ARRAY type instead of None
                return ToolParameter.ToolParameterType.ARRAY
        else:
            return None

    @staticmethod
    def parse_openapi_yaml_to_tool_bundle(
        yaml: str, extra_info: dict[str, Any] | None = None, warning: dict[str, Any] | None = None
    ) -> list[ApiToolBundle]:
        """
        parse openapi yaml to tool bundle

        :param yaml: the yaml string
        :param extra_info: the extra info
        :param warning: the warning message
        :return: the tool bundle
        """
        warning = warning if warning is not None else {}
        extra_info = extra_info if extra_info is not None else {}

        openapi: dict[str, Any] = safe_load(yaml)
        if openapi is None:
            raise ToolApiSchemaError("Invalid openapi yaml.")
        return ApiBasedToolSchemaParser.parse_openapi_to_tool_bundle(openapi, extra_info=extra_info, warning=warning)

    @staticmethod
    def parse_swagger_to_openapi(
        swagger: dict[str, Any], extra_info: dict[str, Any] | None = None, warning: dict[str, Any] | None = None
    ) -> OpenAPISpecDict:
        warning = warning or {}
        """
        parse swagger to openapi

        :param swagger: the swagger dict
        :return: the openapi dict
        """
        # convert swagger to openapi
        info = swagger.get("info", {"title": "Swagger", "description": "Swagger", "version": "1.0.0"})

        servers = swagger.get("servers", [])
        if not servers and swagger.get("host"):
            # Swagger 2.0 declares its server as host + basePath + schemes.
            schemes = swagger.get("schemes") or ["https"]
            scheme = "https" if "https" in schemes else schemes[0]
            servers = [{"url": f"{scheme}://{swagger['host']}{swagger.get('basePath', '')}".rstrip("/")}]

        if len(servers) == 0:
            raise ToolApiSchemaError("No server found in the swagger yaml.")

        converted_openapi: OpenAPISpecDict = {
            "openapi": "3.0.0",
            "info": {
                "title": info.get("title", "Swagger"),
                "description": info.get("description", "Swagger"),
                "version": info.get("version", "1.0.0"),
            },
            "servers": servers,
            "paths": {},
            "components": {"schemas": {}},
        }

        # check paths
        if "paths" not in swagger or len(swagger["paths"]) == 0:
            raise ToolApiSchemaError("No paths found in the swagger yaml.")

        # convert paths
        http_methods = ("get", "post", "put", "delete", "patch", "head", "options", "trace")
        for path, path_item in swagger["paths"].items():
            converted_openapi["paths"][path] = {}
            for method, operation in path_item.items():
                # A Path Item Object may carry non-operation keys such as
                # path-level parameters; only HTTP methods define operations.
                method = str(method).lower()
                if method not in http_methods:
                    continue
                if "operationId" not in operation:
                    raise ToolApiSchemaError(f"No operationId found in operation {method} {path}.")

                if not operation.get("summary") and not operation.get("description"):
                    if warning is not None:
                        warning["missing_summary"] = f"No summary or description found in operation {method} {path}."

                converted_openapi["paths"][path][method] = {
                    "operationId": operation["operationId"],
                    "summary": operation.get("summary") or "",
                    "description": operation.get("description") or "",
                    "parameters": operation.get("parameters", []),
                    "responses": operation.get("responses", {}),
                }

                if "requestBody" in operation:
                    converted_openapi["paths"][path][method]["requestBody"] = operation["requestBody"]

        # convert definitions
        if "definitions" in swagger:
            for name, definition in swagger["definitions"].items():
                converted_openapi["components"]["schemas"][name] = definition

        return converted_openapi

    @staticmethod
    def parse_openai_plugin_json_to_tool_bundle(
        json: str, extra_info: dict[str, Any] | None = None, warning: dict[str, Any] | None = None
    ) -> list[ApiToolBundle]:
        """
        parse openapi plugin yaml to tool bundle

        :param json: the json string
        :param extra_info: the extra info
        :param warning: the warning message
        :return: the tool bundle
        """
        warning = warning if warning is not None else {}
        extra_info = extra_info if extra_info is not None else {}

        try:
            openai_plugin = json_loads(json)
            api = openai_plugin["api"]
            api_url = api["url"]
            api_type = api["type"]
        except JSONDecodeError as caught_error:
            raise ToolProviderNotFoundError("Invalid openai plugin json.") from caught_error

        if api_type != "openapi":
            raise ToolNotSupportedError("Only openapi is supported now.")

        # get openapi yaml
        response = ssrf_proxy.get(
            api_url, headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "}, timeout=5
        )

        try:
            if response.status_code != 200:
                raise ToolProviderNotFoundError("cannot get openapi yaml from url.")

            return ApiBasedToolSchemaParser.parse_openapi_yaml_to_tool_bundle(
                response.text, extra_info=extra_info, warning=warning
            )
        finally:
            response.close()

    @staticmethod
    def auto_parse_to_tool_bundle(
        content: str, extra_info: dict[str, Any] | None = None, warning: dict[str, Any] | None = None
    ) -> tuple[list[ApiToolBundle], ApiProviderSchemaType]:
        """
        auto parse to tool bundle

        :param content: the content
        :param extra_info: the extra info
        :param warning: the warning message
        :return: tools bundle, schema_type
        """
        warning = warning if warning is not None else {}
        extra_info = extra_info if extra_info is not None else {}

        content = content.strip()
        loaded_content = None
        json_error = None
        yaml_error = None

        try:
            loaded_content = json_loads(content)
        except JSONDecodeError as e:
            json_error = e

        if loaded_content is None:
            try:
                loaded_content = safe_load(content)
            except YAMLError as e:
                yaml_error = e
        if loaded_content is None:
            raise ToolApiSchemaError(
                f"Invalid api schema, schema is neither json nor yaml. json error: {str(json_error)},"
                f" yaml error: {str(yaml_error)}"
            )

        swagger_error = None
        openapi_error = None
        openapi_plugin_error = None
        schema_type = None

        if isinstance(loaded_content, dict) and str(loaded_content.get("swagger", "")).startswith("2"):
            openapi_error = ToolApiSchemaError("Swagger 2.0 document is not OpenAPI 3.")
        else:
            try:
                openapi = ApiBasedToolSchemaParser.parse_openapi_to_tool_bundle(
                    loaded_content, extra_info=extra_info, warning=warning
                )
                schema_type = ApiProviderSchemaType.OPENAPI
                return openapi, schema_type
            except ToolApiSchemaError as e:
                openapi_error = e

        # openapi parse error, fallback to swagger
        try:
            converted_swagger = ApiBasedToolSchemaParser.parse_swagger_to_openapi(
                loaded_content, extra_info=extra_info, warning=warning
            )
            schema_type = ApiProviderSchemaType.SWAGGER
            return ApiBasedToolSchemaParser.parse_openapi_to_tool_bundle(
                converted_swagger, extra_info=extra_info, warning=warning
            ), schema_type
        except ToolApiSchemaError as e:
            swagger_error = e
        # swagger parse error, fallback to openai plugin
        try:
            openapi_plugin = ApiBasedToolSchemaParser.parse_openai_plugin_json_to_tool_bundle(
                json_dumps(loaded_content), extra_info=extra_info, warning=warning
            )
            return openapi_plugin, ApiProviderSchemaType.OPENAI_PLUGIN
        except ToolNotSupportedError as e:
            # maybe it's not plugin at all
            openapi_plugin_error = e

        raise ToolApiSchemaError(
            f"Invalid api schema, openapi error: {str(openapi_error)}, swagger error: {str(swagger_error)},"
            f" openapi plugin error: {str(openapi_plugin_error)}"
        )
