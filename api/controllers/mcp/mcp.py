from typing import Any, Union

from flask import Response, request
from flask_restx import Resource
from pydantic import BaseModel, Field, RootModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from controllers.common.schema import register_response_schema_models, register_schema_model
from controllers.mcp import mcp_ns
from core.mcp import types as mcp_types
from core.mcp.server.streamable_http import handle_mcp_request, negotiate_protocol_version
from core.tools.mcp_tool.tool import FORWARDED_IDENTITY_HEADER
from enums import DeploymentEdition
from extensions.ext_database import db
from graphon.variables.input_entities import VariableEntity, VariableEntityType
from libs import helper
from models.enums import AppMCPServerStatus, EndUserType
from models.model import App, AppMCPServer, AppMode, EndUser
from services.enterprise.base import MCPTokenError
from services.enterprise.enterprise_service import EnterpriseService


class MCPRequestError(Exception):
    """Custom exception for MCP request processing errors"""

    def __init__(self, error_code: int, message: str):
        self.error_code = error_code
        self.message = message
        super().__init__(message)


class MCPRequestPayload(BaseModel):
    jsonrpc: str = Field(description="JSON-RPC version (should be '2.0')")
    method: str = Field(description="The method to invoke")
    params: dict[str, Any] | None = Field(default=None, description="Parameters for the method")
    id: int | str | None = Field(default=None, description="Request ID for tracking responses")


class MCPJSONRPCResponse(RootModel[mcp_types.JSONRPCResponse | mcp_types.JSONRPCError]):
    pass


register_schema_model(mcp_ns, MCPRequestPayload)
register_response_schema_models(mcp_ns, MCPJSONRPCResponse)


@mcp_ns.route("/server/<string:server_code>/mcp")
class MCPAppApi(Resource):
    @mcp_ns.expect(mcp_ns.models[MCPRequestPayload.__name__])
    @mcp_ns.doc("handle_mcp_request")
    @mcp_ns.doc(description="Handle Model Context Protocol (MCP) requests for a specific server")
    @mcp_ns.doc(params={"server_code": "Unique identifier for the MCP server"})
    @mcp_ns.response(200, "MCP JSON-RPC response", mcp_ns.models[MCPJSONRPCResponse.__name__])
    @mcp_ns.response(202, "MCP notification accepted")
    @mcp_ns.response(400, "Invalid MCP request or parameters")
    @mcp_ns.response(404, "Server or app not found")
    def post(self, server_code: str):
        """Handle MCP requests for a specific server.

        Processes JSON-RPC formatted requests according to the Model Context Protocol specification.
        Validates the server status and associated app before processing the request.

        Args:
            server_code: Unique identifier for the MCP server

        Returns:
            dict: JSON-RPC response from the MCP handler

        Raises:
            ValidationError: Invalid request format or parameters
        """
        # response-contract:ignore MCP route returns Flask Response from JSON-RPC handler
        args = MCPRequestPayload.model_validate(mcp_ns.payload or {})
        request_id: Union[int, str] | None = args.id
        mcp_request = self._parse_mcp_request(args.model_dump(exclude_none=True))

        # Resolve the negotiated protocol version from the MCP-Protocol-Version header.
        is_initialize = isinstance(mcp_request.root, mcp_types.InitializeRequest)
        header_value = request.headers.get("MCP-Protocol-Version")
        protocol_version = negotiate_protocol_version(header_value, is_initialize)
        if protocol_version is None:
            # A notification never receives a response, even with an unsupported header.
            if isinstance(mcp_request, mcp_types.ClientNotification):
                protocol_version = mcp_types.DEFAULT_NEGOTIATED_VERSION
            else:
                return self._protocol_version_error_response(request_id, header_value)

        sessions = sessionmaker(db.engine, expire_on_commit=False)
        forwarded_email = None
        identity = None
        token = request.headers.get(FORWARDED_IDENTITY_HEADER)
        if (
            request_id is not None
            and isinstance(mcp_request.root, mcp_types.CallToolRequest)
            and token is not None
            and dify_config.DEPLOYMENT_EDITION == DeploymentEdition.ENTERPRISE
        ):
            with sessions.begin() as session:
                mcp_server, app = self._get_mcp_server_and_app(server_code, session)
                self._validate_server_status(mcp_server)
                identity = (mcp_server.id, app.id, app.tenant_id)

            try:
                if not token.strip():
                    raise MCPTokenError("forwarded identity token is empty")
                forwarded_email = EnterpriseService.verify_mcp_identity_token(token, identity[1])
            except MCPTokenError as e:
                return helper.compact_generate_response(
                    {
                        "jsonrpc": "2.0",
                        "id": request_id,
                        "error": {
                            "code": mcp_types.INVALID_REQUEST,
                            "message": f"Forwarded identity rejected: {e}",
                        },
                    }
                )

        with sessions() as session:
            mcp_server, app = self._get_mcp_server_and_app(
                server_code, session, lock_server=forwarded_email is not None
            )
            self._validate_server_status(mcp_server)
            if identity is not None and (mcp_server.id, app.id, app.tenant_id) != identity:
                raise MCPRequestError(mcp_types.INVALID_REQUEST, "Server Not Found")
            forwarded_user = None
            if forwarded_email is not None:
                forwarded_user = self._retrieve_end_user(
                    app.tenant_id, app.id, forwarded_email, session
                ) or self._create_end_user(forwarded_email, app.tenant_id, app.id, forwarded_email, session)
                # Serialize get-or-create on the server row, not application execution.
                session.commit()

            # Get user input form
            user_input_form = self._get_user_input_form(app)

            # Handle notification vs request differently
            response = self._process_mcp_message(
                mcp_request, request_id, app, mcp_server, user_input_form, session, protocol_version, forwarded_user
            )
            session.commit()
            return response

    def _protocol_version_error_response(
        self, request_id: Union[int, str] | None, header_value: str | None
    ) -> Response:
        """Return a JSON-RPC error for an unsupported MCP-Protocol-Version header.

        Per JSON-RPC 2.0, an error whose request id is unknown uses a null id, so we echo the
        offending request's id directly (None -> null) instead of fabricating a placeholder.
        """
        error_data = mcp_types.ErrorData(
            code=mcp_types.INVALID_REQUEST,
            message=f"Unsupported MCP-Protocol-Version: {header_value}",
        )
        error_response = {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": error_data.model_dump(by_alias=True, mode="json", exclude_none=True),
        }
        return helper.compact_generate_response(error_response)

    def _get_mcp_server_and_app(
        self, server_code: str, session: Session, *, lock_server: bool = False
    ) -> tuple[AppMCPServer, App]:
        """Load the target in a fresh transaction; lock it before reading users when creating a forwarded identity."""
        query = select(AppMCPServer).where(AppMCPServer.server_code == server_code).limit(1)
        if lock_server:
            query = query.with_for_update()
        mcp_server = session.scalar(query)
        if not mcp_server:
            raise MCPRequestError(mcp_types.INVALID_REQUEST, "Server Not Found")

        app = session.scalar(
            select(App).where(App.id == mcp_server.app_id, App.tenant_id == mcp_server.tenant_id).limit(1)
        )
        if not app:
            raise MCPRequestError(mcp_types.INVALID_REQUEST, "App Not Found")

        return mcp_server, app

    def _validate_server_status(self, mcp_server: AppMCPServer):
        """Validate MCP server status"""
        if mcp_server.status != AppMCPServerStatus.ACTIVE:
            raise MCPRequestError(mcp_types.INVALID_REQUEST, "Server is not active")

    def _process_mcp_message(
        self,
        mcp_request: mcp_types.ClientRequest | mcp_types.ClientNotification,
        request_id: Union[int, str] | None,
        app: App,
        mcp_server: AppMCPServer,
        user_input_form: list[VariableEntity],
        session: Session,
        protocol_version: str,
        forwarded_user: EndUser | None,
    ) -> Response:
        """Process MCP message (notification or request)"""
        if isinstance(mcp_request, mcp_types.ClientNotification):
            return self._handle_notification(mcp_request)
        else:
            return self._handle_request(
                mcp_request, request_id, app, mcp_server, user_input_form, session, protocol_version, forwarded_user
            )

    def _handle_notification(self, mcp_request: mcp_types.ClientNotification) -> Response:
        """Handle MCP notification"""
        # For notifications, only support init notification
        if mcp_request.root.method != "notifications/initialized":
            raise MCPRequestError(mcp_types.INVALID_REQUEST, "Invalid notification method")
        # Return HTTP 202 Accepted for notifications (no response body)
        return Response("", status=202, content_type="application/json")

    def _handle_request(
        self,
        mcp_request: mcp_types.ClientRequest,
        request_id: Union[int, str] | None,
        app: App,
        mcp_server: AppMCPServer,
        user_input_form: list[VariableEntity],
        session: Session,
        protocol_version: str,
        forwarded_user: EndUser | None,
    ) -> Response:
        """Handle MCP request"""
        if request_id is None:
            raise MCPRequestError(mcp_types.INVALID_REQUEST, "Request ID is required")

        result = self._handle_mcp_request(
            app, mcp_server, mcp_request, user_input_form, session, request_id, protocol_version, forwarded_user
        )
        if result is None:
            # This shouldn't happen for requests, but handle gracefully
            raise MCPRequestError(mcp_types.INTERNAL_ERROR, "No response generated for request")

        return helper.compact_generate_response(result.model_dump(by_alias=True, mode="json", exclude_none=True))

    def _get_user_input_form(self, app: App) -> list[VariableEntity]:
        """Get and convert user input form"""
        # Get raw user input form based on app mode
        if app.mode in {AppMode.ADVANCED_CHAT, AppMode.WORKFLOW}:
            if not app.workflow:
                raise MCPRequestError(mcp_types.INVALID_REQUEST, "App is unavailable")
            raw_user_input_form = app.workflow.user_input_form(to_old_structure=True)
        else:
            if not app.app_model_config:
                raise MCPRequestError(mcp_types.INVALID_REQUEST, "App is unavailable")
            features_dict = app.app_model_config.to_dict()
            raw_user_input_form = features_dict.get("user_input_form", [])

        # Convert to VariableEntity objects
        try:
            return self._convert_user_input_form(raw_user_input_form)
        except ValidationError as e:
            raise MCPRequestError(mcp_types.INVALID_PARAMS, f"Invalid user_input_form: {str(e)}")

    def _convert_user_input_form(self, raw_form: list[dict[str, Any]]) -> list[VariableEntity]:
        """Convert raw user input form to VariableEntity objects"""
        return [self._create_variable_entity(item) for item in raw_form]

    def _create_variable_entity(self, item: dict[str, Any]) -> VariableEntity:
        """Create a single VariableEntity from raw form item"""
        variable_type_raw: str = item.get("type", "") or list(item.keys())[0]
        try:
            variable_type = VariableEntityType(variable_type_raw)
        except ValueError as e:
            raise MCPRequestError(
                mcp_types.INVALID_PARAMS, f"Invalid user_input_form variable type: {variable_type_raw}"
            ) from e
        variable = item[variable_type_raw]

        return VariableEntity(
            type=variable_type,
            variable=variable.get("variable"),
            description=variable.get("description") or "",
            label=variable.get("label"),
            required=variable.get("required", False),
            max_length=variable.get("max_length"),
            options=variable.get("options") or [],
            json_schema=variable.get("json_schema"),
        )

    def _parse_mcp_request(self, args: dict[str, Any]) -> mcp_types.ClientRequest | mcp_types.ClientNotification:
        """Parse and validate MCP request"""
        try:
            return mcp_types.ClientRequest.model_validate(args)
        except ValidationError:
            try:
                return mcp_types.ClientNotification.model_validate(args)
            except ValidationError as e:
                raise MCPRequestError(mcp_types.INVALID_PARAMS, f"Invalid MCP request: {str(e)}")

    def _retrieve_end_user(self, tenant_id: str, app_id: str, session_id: str, session: Session) -> EndUser | None:
        """Get the user within the caller's transaction without taking another connection."""
        return session.scalar(
            select(EndUser)
            .where(
                EndUser.tenant_id == tenant_id,
                EndUser.app_id == app_id,
                EndUser.session_id == session_id,
                EndUser.type == EndUserType.MCP,
            )
            .limit(1)
        )

    def _create_end_user(self, name: str, tenant_id: str, app_id: str, session_id: str, session: Session) -> EndUser:
        """Create end user in existing session"""
        end_user = EndUser(
            tenant_id=tenant_id,
            app_id=app_id,
            type=EndUserType.MCP,
            name=name,
            session_id=session_id,
        )
        session.add(end_user)
        session.flush()  # Use flush instead of commit to keep transaction open
        session.refresh(end_user)
        return end_user

    def _handle_mcp_request(
        self,
        app: App,
        mcp_server: AppMCPServer,
        mcp_request: mcp_types.ClientRequest,
        user_input_form: list[VariableEntity],
        session: Session,
        request_id: Union[int, str],
        protocol_version: str,
        end_user: EndUser | None,
    ) -> mcp_types.JSONRPCResponse | mcp_types.JSONRPCError | None:
        """Run as the verified user, or resolve the shared user when no identity was forwarded."""
        if end_user is None:
            end_user = self._retrieve_end_user(mcp_server.tenant_id, app.id, mcp_server.id, session)

            if not end_user and isinstance(mcp_request.root, mcp_types.InitializeRequest):
                client_info = mcp_request.root.params.clientInfo
                client_name = f"{client_info.name}@{client_info.version}"
                end_user = self._create_end_user(client_name, app.tenant_id, app.id, mcp_server.id, session)

        return handle_mcp_request(
            session, app, mcp_request, user_input_form, mcp_server, end_user, request_id, protocol_version
        )
