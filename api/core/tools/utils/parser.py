import re
from collections.abc import Mapping
from json import dumps as json_dumps
from json import loads as json_loads
from json.decoder import JSONDecodeError
from typing import Any, TypedDict

from flask import has_request_context, request
from yaml import YAMLError, safe_load

from core.helper import ssrf_proxy
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_bundle import ApiToolBundle
from core.tools.entities.tool_entities import ApiProviderSchemaType, ToolParameter
from core.tools.errors import ToolApiSchemaError, ToolNotSupportedError, ToolProviderNotFoundError
from libs.http_headers import content_type_media_type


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


class ApiBasedToolSchemaParser:
    @staticmethod
    def parse_openapi_to_tool_bundle(
        openapi: Mapping[str, Any], extra_info: dict[str, Any] | None = None, warning: dict[str, Any] | None = None
    ) -> list[ApiToolBundle]:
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
                            "operation": path_item[method],
                        }
                    )

        # get all parameters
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
                        interface["operation"]["parameters"][i] = root
                for parameter in interface["operation"]["parameters"]:
                    # Handle complex type defaults that are not supported by PluginParameter
                    default_value = None
                    if "schema" in parameter and "default" in parameter["schema"]:
                        default_value = ApiBasedToolSchemaParser._sanitize_default_value(parameter["schema"]["default"])

                    tool_parameter = ToolParameter(
                        name=parameter["name"],
                        label=I18nObject(en_US=parameter["name"], zh_Hans=parameter["name"]),
                        human_description=I18nObject(
                            en_US=parameter.get("description", ""), zh_Hans=parameter.get("description", "")
                        ),
                        type=ToolParameter.ToolParameterType.STRING,
                        required=parameter.get("required", False),
                        form=ToolParameter.ToolParameterForm.LLM,
                        llm_description=parameter.get("description"),
                        default=default_value,
                        placeholder=I18nObject(
                            en_US=parameter.get("description", ""), zh_Hans=parameter.get("description", "")
                        ),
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
                    for content_type, content in request_body["content"].items():
                        # if there is a reference, get the reference and overwrite the content
                        if "schema" not in content:
                            continue

                        if "$ref" in content["schema"]:
                            # get the reference
                            root = openapi
                            reference = content["schema"]["$ref"].split("/")[1:]
                            for ref in reference:
                                root = root[ref]
                            # overwrite the content
                            interface["operation"]["requestBody"]["content"][content_type]["schema"] = root

                            # handle allOf reference in schema properties
                            for prop_dict in root.get("properties", {}).values():
                                for item in prop_dict.get("allOf", []):
                                    if "$ref" in item:
                                        ref_schema = openapi
                                        reference = item["$ref"].split("/")[1:]
                                        for ref in reference:
                                            ref_schema = ref_schema[ref]
                                    else:
                                        ref_schema = item
                                    for key, value in ref_schema.items():
                                        if isinstance(value, list):
                                            if key not in prop_dict:
                                                prop_dict[key] = []
                                            # extends list field
                                            if isinstance(prop_dict[key], list):
                                                prop_dict[key].extend(value)
                                        elif key not in prop_dict:
                                            # add new field
                                            prop_dict[key] = value
                                if "allOf" in prop_dict:
                                    del prop_dict["allOf"]

                        # parse body parameters
                        if "schema" in interface["operation"]["requestBody"]["content"][content_type]:
                            body_schema = interface["operation"]["requestBody"]["content"][content_type]["schema"]
                            required = body_schema.get("required", [])
                            properties = body_schema.get("properties", {})
                            for name, property in properties.items():
                                # Handle complex type defaults that are not supported by PluginParameter
                                default_value = ApiBasedToolSchemaParser._sanitize_default_value(
                                    property.get("default", None)
                                )

                                tool = ToolParameter(
                                    name=name,
                                    label=I18nObject(en_US=name, zh_Hans=name),
                                    human_description=I18nObject(
                                        en_US=property.get("description", ""), zh_Hans=property.get("description", "")
                                    ),
                                    type=ToolParameter.ToolParameterType.STRING,
                                    required=name in required,
                                    form=ToolParameter.ToolParameterForm.LLM,
                                    llm_description=property.get("description", ""),
                                    default=default_value,
                                    placeholder=I18nObject(
                                        en_US=property.get("description", ""), zh_Hans=property.get("description", "")
                                    ),
                                )
                                # check if there is a type
                                typ = ApiBasedToolSchemaParser._get_tool_parameter_type(property)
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

                consumes = operation["consumes"] if operation.get("consumes") is not None else swagger.get("consumes")
                parameters, request_body = ApiBasedToolSchemaParser._convert_swagger_payload_parameters(
                    operation.get("parameters") or [], consumes or [], swagger.get("definitions") or {}
                )
                converted_openapi["paths"][path][method] = {
                    "operationId": operation["operationId"],
                    "summary": operation.get("summary") or "",
                    "description": operation.get("description") or "",
                    "parameters": parameters,
                    "responses": operation.get("responses", {}),
                }

                if "requestBody" in operation:
                    request_body = operation["requestBody"]
                if request_body is not None:
                    converted_openapi["paths"][path][method]["requestBody"] = request_body

        # convert definitions
        if "definitions" in swagger:
            for name, definition in swagger["definitions"].items():
                converted_openapi["components"]["schemas"][name] = definition

        # definitions now live under components/schemas, so references must point there
        converted_openapi["paths"] = ApiBasedToolSchemaParser._swagger_refs_to_openapi(converted_openapi["paths"])
        converted_openapi["components"] = ApiBasedToolSchemaParser._swagger_refs_to_openapi(
            converted_openapi["components"]
        )

        return converted_openapi

    @staticmethod
    def _convert_swagger_payload_parameters(
        parameters: list[dict[str, Any]], consumes: list[str], definitions: Mapping[str, Any]
    ) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
        """Turn Swagger 2.0 ``in: body`` and ``in: formData`` parameters into an OpenAPI 3 request body.

        OpenAPI 3 has no such parameter locations, so custom tools would otherwise drop the payload.
        Like OpenAPI 3 request bodies, only the properties of an object schema become tool parameters.
        """
        other_parameters: list[dict[str, Any]] = []
        body_parameter: dict[str, Any] | None = None
        form_properties: dict[str, Any] = {}
        form_required: list[str] = []
        for parameter in parameters:
            if parameter.get("in") == "body":
                body_parameter = parameter
            elif parameter.get("in") == "formData":
                name = parameter["name"]
                schema = {
                    key: value
                    for key, value in parameter.items()
                    if key not in {"name", "in", "required", "collectionFormat", "allowEmptyValue"}
                }
                if schema.get("type") == "file":
                    schema.update(type="string", format="binary")
                form_properties[name] = schema
                if parameter.get("required"):
                    form_required.append(name)
            else:
                other_parameters.append(parameter)

        media_types = [content_type_media_type(content_type) for content_type in consumes]
        if body_parameter is not None:
            body_schema = body_parameter.get("schema") or {}
            ref = body_schema.get("$ref") if isinstance(body_schema, dict) else None
            resolvable = ref is None or (
                isinstance(ref, str)
                and ref.startswith("#/definitions/")
                and ref[len("#/definitions/") :] in definitions
            )
            if not isinstance(body_schema, dict) or not resolvable:
                # Keep a body schema the converter cannot resolve where it was, so the import still succeeds.
                return parameters, None
            json_allowed = not media_types or "application/json" in media_types or "*/*" in media_types
            content_type = "application/json" if json_allowed else consumes[0]
            request_body: dict[str, Any] = {
                "required": bool(body_parameter.get("required")),
                "content": {content_type: {"schema": body_schema}},
            }
            if body_parameter.get("description"):
                request_body["description"] = body_parameter["description"]
            return other_parameters, request_body

        if not form_properties:
            return other_parameters, None
        form_media_types = ("application/x-www-form-urlencoded", "multipart/form-data")
        if any(schema.get("format") == "binary" for schema in form_properties.values()):
            content_type = "multipart/form-data"
        else:
            content_type = next((m for m in media_types if m in form_media_types), form_media_types[0])
        form_schema: dict[str, Any] = {"type": "object", "properties": form_properties}
        if form_required:
            form_schema["required"] = form_required
        return other_parameters, {"required": bool(form_required), "content": {content_type: {"schema": form_schema}}}

    @staticmethod
    def _swagger_refs_to_openapi(value: Any) -> Any:
        """Point Swagger 2.0 ``#/definitions/`` references at ``#/components/schemas/``."""
        if isinstance(value, dict):
            return {
                key: (
                    "#/components/schemas/" + item[len("#/definitions/") :]
                    if key == "$ref" and isinstance(item, str) and item.startswith("#/definitions/")
                    else ApiBasedToolSchemaParser._swagger_refs_to_openapi(item)
                )
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [ApiBasedToolSchemaParser._swagger_refs_to_openapi(item) for item in value]
        return value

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
