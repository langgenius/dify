from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from types import TracebackType
from typing import Self, override

import pytest
from sqlalchemy.orm import Session, sessionmaker

from core.external_data_tool.api.api import ApiExternalDataTool, ApiToolConfig
from models.api_based_extension import APIBasedExtension, APIBasedExtensionPoint

type _RequestParams = Mapping[str, str | Mapping[str, str] | None]
type _ResponsePayload = dict[str, str | int]


def _fake_decrypt_token(tenant_id: str, token: str) -> str:
    del tenant_id, token
    return "decrypted_key"


@dataclass
class _RecordedRequest:
    api_endpoint: str
    api_key: str
    point: APIBasedExtensionPoint
    params: _RequestParams


@dataclass
class _FakeExtensionRequestor:
    api_endpoint: str
    api_key: str
    response: _ResponsePayload
    recorded_requests: list[_RecordedRequest] = field(default_factory=list)
    on_request: Callable[[], None] | None = None

    def request(self, point: APIBasedExtensionPoint, params: _RequestParams) -> _ResponsePayload:
        if self.on_request is not None:
            self.on_request()
        self.recorded_requests.append(
            _RecordedRequest(
                api_endpoint=self.api_endpoint,
                api_key=self.api_key,
                point=point,
                params=params,
            )
        )
        return self.response


@pytest.fixture
def api_extension(sqlite_session: Session) -> APIBasedExtension:
    extension = APIBasedExtension(
        tenant_id="tenant_id",
        name="Test extension",
        api_endpoint="http://api",
        api_key="encrypted_key",
    )
    extension.id = "ext_id"
    sqlite_session.add(extension)
    sqlite_session.commit()
    return extension


def test_api_external_data_tool_name() -> None:
    assert ApiExternalDataTool.name == "api"


@pytest.mark.usefixtures("unbound_session_factory")
def test_validate_config_success(
    api_extension: APIBasedExtension,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    # Should not raise exception
    ApiExternalDataTool.validate_config(
        "tenant_id",
        ApiToolConfig(api_based_extension_id="ext_id"),
        session_maker=sqlite_session_factory,
    )


def test_validate_config_missing_id(sqlite_session: Session) -> None:
    with pytest.raises(ValueError, match="api_based_extension_id is required"):
        ApiExternalDataTool.validate_config("tenant_id", ApiToolConfig())


@pytest.mark.usefixtures("unbound_session_factory")
def test_validate_config_invalid_id(sqlite_session_factory: sessionmaker[Session]) -> None:
    with pytest.raises(ValueError, match="api_based_extension_id is invalid"):
        ApiExternalDataTool.validate_config(
            "tenant_id",
            ApiToolConfig(api_based_extension_id="ext_id"),
            session_maker=sqlite_session_factory,
        )


@pytest.mark.usefixtures("unbound_session_factory")
def test_validate_config_rejects_other_tenant_extension(
    api_extension: APIBasedExtension,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with pytest.raises(ValueError, match="api_based_extension_id is invalid"):
        ApiExternalDataTool.validate_config(
            "other_tenant",
            ApiToolConfig(api_based_extension_id="ext_id"),
            session_maker=sqlite_session_factory,
        )


@pytest.fixture
def api_tool(sqlite_session_factory: sessionmaker[Session]) -> ApiExternalDataTool:
    return ApiExternalDataTool(
        tenant_id="tenant_id",
        app_id="app_id",
        variable="var1",
        config=ApiToolConfig(api_based_extension_id="ext_id"),
        session_maker=sqlite_session_factory,
    )


@pytest.mark.usefixtures("unbound_session_factory")
def test_query_success(
    api_extension: APIBasedExtension,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    recorded_requests: list[_RecordedRequest] = []

    def _build_requestor(api_endpoint: str, api_key: str) -> _FakeExtensionRequestor:
        return _FakeExtensionRequestor(
            api_endpoint=api_endpoint,
            api_key=api_key,
            response={"result": "success_result"},
            recorded_requests=recorded_requests,
        )

    tool = ApiExternalDataTool(
        tenant_id="tenant_id",
        app_id="app_id",
        variable="var1",
        config=ApiToolConfig(api_based_extension_id="ext_id"),
        session_maker=sqlite_session_factory,
        token_decryptor=_fake_decrypt_token,
        requestor_factory=_build_requestor,
    )

    res = tool.query({"input1": "value1"}, "query_str")

    assert res == "success_result"
    assert recorded_requests == [
        _RecordedRequest(
            api_endpoint="http://api",
            api_key="decrypted_key",
            point=APIBasedExtensionPoint.APP_EXTERNAL_DATA_TOOL_QUERY,
            params={"app_id": "app_id", "tool_variable": "var1", "inputs": {"input1": "value1"}, "query": "query_str"},
        )
    ]


def test_query_missing_config(sqlite_session: Session) -> None:
    api_tool = ApiExternalDataTool(tenant_id="tenant_id", app_id="app_id", variable="var1")
    api_tool.config = None  # Force None
    with pytest.raises(ValueError, match="config is required"):
        api_tool.query({}, sqlite_session, "")


def test_query_missing_extension_id(sqlite_session: Session) -> None:
    api_tool = ApiExternalDataTool(tenant_id="tenant_id", app_id="app_id", variable="var1", config={"dummy": "value"})
    with pytest.raises(AssertionError, match="api_based_extension_id is required"):
        api_tool.query({}, sqlite_session, "")


@pytest.mark.usefixtures("unbound_session_factory")
def test_query_invalid_extension(api_tool: ApiExternalDataTool) -> None:
    with pytest.raises(ValueError, match=".*error: api_based_extension_id is invalid"):
        api_tool.query({}, sqlite_session, "")


@pytest.mark.usefixtures("unbound_session_factory")
def test_query_rejects_other_tenant_extension(
    api_extension: APIBasedExtension,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    other_tenant_tool = ApiExternalDataTool(
        tenant_id="other_tenant",
        app_id="app_id",
        variable="var1",
        config=ApiToolConfig(api_based_extension_id="ext_id"),
        session_maker=sqlite_session_factory,
    )
    with pytest.raises(ValueError, match=".*error: api_based_extension_id is invalid"):
        other_tenant_tool.query({}, "")


@pytest.mark.usefixtures("unbound_session_factory")
def test_query_closes_session_before_outbound_request(
    api_extension: APIBasedExtension,
    sqlite_session: Session,
) -> None:
    opened_sessions = 0
    closed_sessions = 0

    class _TrackedSession(Session):
        @override
        def __enter__(self) -> Self:
            nonlocal opened_sessions
            opened_sessions += 1
            return super().__enter__()

        @override
        def __exit__(
            self,
            type_: type[BaseException] | None,
            value: BaseException | None,
            traceback: TracebackType | None,
        ) -> None:
            nonlocal closed_sessions
            try:
                super().__exit__(type_, value, traceback)
            finally:
                closed_sessions += 1

    tracked_session_maker: sessionmaker[Session] = sessionmaker(
        bind=sqlite_session.get_bind(),
        class_=_TrackedSession,
        expire_on_commit=False,
    )
    session_states_at_request: list[tuple[int, int]] = []

    def _build_requestor(api_endpoint: str, api_key: str) -> _FakeExtensionRequestor:
        return _FakeExtensionRequestor(
            api_endpoint=api_endpoint,
            api_key=api_key,
            response={"result": "ok"},
            on_request=lambda: session_states_at_request.append((opened_sessions, closed_sessions)),
        )

    tracked_tool = ApiExternalDataTool(
        tenant_id="tenant_id",
        app_id="app_id",
        variable="var1",
        config=ApiToolConfig(api_based_extension_id="ext_id"),
        session_maker=tracked_session_maker,
        token_decryptor=_fake_decrypt_token,
        requestor_factory=_build_requestor,
    )

    assert tracked_tool.query({}, None) == "ok"
    assert session_states_at_request == [(1, 1)]


@pytest.mark.usefixtures("unbound_session_factory")
def test_query_requestor_init_error(
    api_extension: APIBasedExtension,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    def _failing_requestor(api_endpoint: str, api_key: str) -> _FakeExtensionRequestor:
        del api_endpoint, api_key
        raise RuntimeError("init error")

    tool = ApiExternalDataTool(
        tenant_id="tenant_id",
        app_id="app_id",
        variable="var1",
        config=ApiToolConfig(api_based_extension_id="ext_id"),
        session_maker=sqlite_session_factory,
        token_decryptor=_fake_decrypt_token,
        requestor_factory=_failing_requestor,
    )

    with pytest.raises(ValueError, match=".*error: init error"):
        tool.query({}, "")


@pytest.mark.usefixtures("unbound_session_factory")
def test_query_no_result_in_response(
    api_extension: APIBasedExtension,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    def _build_requestor(api_endpoint: str, api_key: str) -> _FakeExtensionRequestor:
        return _FakeExtensionRequestor(
            api_endpoint=api_endpoint,
            api_key=api_key,
            response={"other": "value"},
        )

    tool = ApiExternalDataTool(
        tenant_id="tenant_id",
        app_id="app_id",
        variable="var1",
        config=ApiToolConfig(api_based_extension_id="ext_id"),
        session_maker=sqlite_session_factory,
        token_decryptor=_fake_decrypt_token,
        requestor_factory=_build_requestor,
    )

    with pytest.raises(ValueError, match=".*error: result not found in response"):
        tool.query({}, "")


@pytest.mark.usefixtures("unbound_session_factory")
def test_query_result_not_string(
    api_extension: APIBasedExtension,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    def _build_requestor(api_endpoint: str, api_key: str) -> _FakeExtensionRequestor:
        return _FakeExtensionRequestor(
            api_endpoint=api_endpoint,
            api_key=api_key,
            response={"result": 123},
        )

    tool = ApiExternalDataTool(
        tenant_id="tenant_id",
        app_id="app_id",
        variable="var1",
        config=ApiToolConfig(api_based_extension_id="ext_id"),
        session_maker=sqlite_session_factory,
        token_decryptor=_fake_decrypt_token,
        requestor_factory=_build_requestor,
    )

    with pytest.raises(ValueError, match=".*error: result is not string"):
        tool.query({}, "")
