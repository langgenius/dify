from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from threading import Barrier, Lock
from typing import Literal, overload, override

import httpx
import pytest
from lark_oapi.core.exception import ObtainAccessTokenException
from pydantic import ValidationError
from pytest_mock import MockerFixture

from core.human_input import ButtonStyle
from core.human_input_v2.entities import IMProvider
from core.human_input_v2.im_integration.adapters import (
    CorrelationToken,
    CredentialTestFailure,
    CredentialTestFailureKind,
    Directory,
    DirectoryEntry,
    DirectoryReadFailure,
    DynamicCardMessagingError,
    MessageAccepted,
    MessageLocator,
    MessageSendingError,
    ProviderUserId,
    ReplacementError,
    ReplacementErrorKind,
    StaticCardIntent,
)
from core.human_input_v2.im_integration.adapters import feishu_lark as adapter_module
from core.human_input_v2.im_integration.adapters.credentials import FeishuCredentials, LarkCredentials
from core.human_input_v2.im_integration.adapters.entities import IMProviderError
from core.human_input_v2.im_integration.adapters.feishu_lark import (
    FeishuIMProviderAdapter,
    LarkIMProviderAdapter,
)
from core.human_input_v2.resolved_form import (
    DateInput,
    DateTimeInput,
    FileInput,
    FileListInput,
    FormPart,
    MarkdownFragment,
    ParagraphInput,
    ResolvedForm,
    SelectInput,
    UserAction,
)


class FakeSDKGateway:
    def request_tenant_access_token(self) -> str:
        return "sanitized-access-token"

    def __init__(self) -> None:
        self.tenant_responses: list[Mapping[str, object] | Exception] = []
        self.scope_responses: list[Mapping[str, object] | Exception] = []
        self.department_responses: list[Mapping[str, object] | Exception] = []
        self.user_responses: list[Mapping[str, object] | Exception] = []
        self.create_responses: list[Mapping[str, object] | Exception] = []
        self.patch_responses: list[Mapping[str, object] | Exception] = []
        self.calls: list[tuple[str, tuple[str, str, str | None] | tuple[str, str | None] | str | None]] = []

    @staticmethod
    def _next(responses: list[Mapping[str, object] | Exception]) -> Mapping[str, object]:
        response = responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def query_tenant(self, *, request_option: object = None) -> Mapping[str, object]:
        del request_option
        self.calls.append(("query_tenant", None))
        return self._next(self.tenant_responses)

    def list_scope(self, page_token: str | None, *, request_option: object = None) -> Mapping[str, object]:
        del request_option
        self.calls.append(("list_scope", page_token))
        return self._next(self.scope_responses)

    def list_departments(
        self,
        department_id: adapter_module._DepartmentIdentity,
        page_token: str | None,
        *,
        request_option: object = None,
    ) -> Mapping[str, object]:
        del request_option
        self.calls.append(("list_departments", (department_id.value, page_token)))
        return self._next(self.department_responses)

    def list_users(
        self, department_id: adapter_module._DepartmentIdentity, page_token: str | None
    ) -> Mapping[str, object]:
        self.calls.append(("list_users", (department_id.value, page_token)))
        return self._next(self.user_responses)

    def create_message(self, receive_id: str, msg_type: str, content: str) -> Mapping[str, object]:
        self.calls.append(("create_message", (receive_id, msg_type, content)))
        return self._next(self.create_responses)

    def patch_message(self, message_id: str, content: str) -> Mapping[str, object]:
        self.calls.append(("patch_message", (message_id, content)))
        return self._next(self.patch_responses)


class IdentityAwareFakeSDKGateway(FakeSDKGateway):
    """Capture the private department identity sent across the SDK boundary."""

    @override
    def list_departments(
        self,
        department_id: adapter_module._DepartmentIdentity,
        page_token: str | None,
        *,
        request_option: object = None,
    ) -> Mapping[str, object]:
        del request_option
        self.calls.append(("list_departments", (department_id.value, department_id.id_type, page_token)))
        return self._next(self.department_responses)

    @override
    def list_users(
        self, department_id: adapter_module._DepartmentIdentity, page_token: str | None
    ) -> Mapping[str, object]:
        self.calls.append(("list_users", (department_id.value, department_id.id_type, page_token)))
        return self._next(self.user_responses)


@overload
def _credentials(provider: Literal[IMProvider.FEISHU]) -> FeishuCredentials: ...


@overload
def _credentials(provider: Literal[IMProvider.LARK]) -> LarkCredentials: ...


def _credentials(
    provider: Literal[IMProvider.FEISHU, IMProvider.LARK],
) -> FeishuCredentials | LarkCredentials:
    values = {
        "provider": provider,
        "app_id": "cli_sanitized_app",
        "app_secret": "sanitized-app-secret",
        "verification_token": "sanitized-verification-token",
        "encrypt_key": "sanitized-encrypt-key",
    }
    if provider is IMProvider.FEISHU:
        return FeishuCredentials.model_validate(values)
    return LarkCredentials.model_validate(values)


def _adapter(
    monkeypatch: pytest.MonkeyPatch,
    provider: Literal[IMProvider.FEISHU, IMProvider.LARK],
    gateway: FakeSDKGateway,
) -> FeishuIMProviderAdapter | LarkIMProviderAdapter:
    monkeypatch.setattr(adapter_module, "_create_sdk_gateway", lambda _credentials, _domain: gateway)
    if provider is IMProvider.FEISHU:
        return FeishuIMProviderAdapter(_credentials(provider))
    return LarkIMProviderAdapter(_credentials(provider))


def _tenant_response() -> Mapping[str, object]:
    return {"code": 0, "data": {"tenant": {"tenant_key": "tenant_sanitized"}}}


def _accepted_card_reference(
    monkeypatch: pytest.MonkeyPatch,
    provider: Literal[IMProvider.FEISHU, IMProvider.LARK],
) -> MessageLocator:
    source_gateway = FakeSDKGateway()
    source_gateway.tenant_responses.append(_tenant_response())
    source_gateway.create_responses.append({"code": 0, "data": {"message_id": "om_sanitized_card"}})
    source = _adapter(monkeypatch, provider, source_gateway)
    accepted = source.dynamic_card_messaging.send_card(
        ProviderUserId("union_sanitized_user"),
        _intent(),
        CorrelationToken("opaque-correlation-token"),
    )
    assert isinstance(accepted, MessageAccepted)
    return accepted.locator


def _assert_invalid_reference_without_mutation(
    monkeypatch: pytest.MonkeyPatch,
    provider: Literal[IMProvider.FEISHU, IMProvider.LARK],
    opaque: str,
) -> None:
    invalid = MessageLocator(opaque)
    replacement_gateway = FakeSDKGateway()
    replacement = _adapter(monkeypatch, provider, replacement_gateway)

    result = replacement.dynamic_card_messaging.replace_with_static(invalid, StaticCardIntent("Submitted"))

    assert isinstance(result, ReplacementError)
    assert result.kind is ReplacementErrorKind.INVALID_REFERENCE
    assert replacement_gateway.calls == []


def _page(
    items: list[Mapping[str, object]],
    *,
    next_page_token: str | None = None,
) -> Mapping[str, object]:
    return {
        "code": 0,
        "data": {
            "items": items,
            "has_more": next_page_token is not None,
            "page_token": next_page_token,
        },
    }


def _scope_page(
    *,
    department_ids: list[str] | None = None,
    user_ids: list[str] | None = None,
    next_page_token: str | None = None,
) -> Mapping[str, object]:
    return {
        "code": 0,
        "data": {
            "department_ids": department_ids or [],
            "user_ids": user_ids or [],
            "has_more": next_page_token is not None,
            "page_token": next_page_token,
        },
    }


def _intent(input_type: str = "paragraph") -> ResolvedForm:
    if input_type == "select":
        input_block: FormPart = SelectInput(
            output_variable_name="comment", options=("Approve", "Reject"), resolved_default_value="Approve"
        )
    elif input_type == "date":
        input_block = DateInput(output_variable_name="comment", resolved_default_value="2026-11-25")
    elif input_type == "datetime":
        input_block = DateTimeInput(output_variable_name="comment", resolved_default_value="2026-11-25T14:30:00Z")
    elif input_type == "file":
        input_block = FileInput(
            output_variable_name="comment",
            allowed_file_types=(),
            allowed_file_extensions=(),
            allowed_file_upload_methods=(),
        )
    elif input_type == "file-list":
        input_block = FileListInput(
            output_variable_name="comment",
            allowed_file_types=(),
            allowed_file_extensions=(),
            allowed_file_upload_methods=(),
            number_limits=1,
        )
    else:
        input_block = ParagraphInput(output_variable_name="comment", resolved_default_value="Initial")
    return ResolvedForm(
        title="Approval",
        parts=(MarkdownFragment(text="Rendered **content**"), input_block),
        actions=(
            UserAction(id="approve", title="Approve", button_style=ButtonStyle.PRIMARY),
            UserAction(id="reject", title="Reject", button_style=ButtonStyle.DEFAULT),
        ),
        legacy_form_content="This value must not be rendered",
    )


@pytest.mark.parametrize(
    ("tenant_response", "scope_response", "expected_kind"),
    [
        ({"code": 99991663, "msg": "sanitized rejection"}, None, CredentialTestFailureKind.AUTHENTICATION_REJECTED),
        ({"code": 0, "data": {"tenant": {}}}, None, CredentialTestFailureKind.TENANT_ID_UNAVAILABLE),
        (_tenant_response(), {"code": 403, "msg": "sanitized permission rejection"}, CredentialTestFailureKind.UNKNOWN),
    ],
)
@pytest.mark.parametrize("provider", [IMProvider.FEISHU, IMProvider.LARK])
def test_credential_failure_is_classified_and_safe(
    provider: Literal[IMProvider.FEISHU, IMProvider.LARK],
    monkeypatch: pytest.MonkeyPatch,
    tenant_response: Mapping[str, object],
    scope_response: Mapping[str, object] | None,
    expected_kind: CredentialTestFailureKind,
) -> None:
    gateway = FakeSDKGateway()
    gateway.tenant_responses.append(tenant_response)
    if scope_response is not None:
        gateway.scope_responses.append(scope_response)
    adapter = _adapter(monkeypatch, provider, gateway)

    if expected_kind is CredentialTestFailureKind.TENANT_ID_UNAVAILABLE:
        with pytest.raises(IMProviderError):
            adapter.test_credentials()
        return
    result = adapter.test_credentials()

    assert isinstance(result, CredentialTestFailure)
    assert result.kind is expected_kind
    assert "sanitized rejection" not in result.reason
    assert "sanitized-app-secret" not in result.reason


@pytest.mark.parametrize("provider", [IMProvider.FEISHU, IMProvider.LARK])
@pytest.mark.parametrize("stage", ["tenant", "scope", "department"])
def test_credential_failure_preserves_provider_code_and_explicit_permission_violations(
    monkeypatch: pytest.MonkeyPatch,
    provider: Literal[IMProvider.FEISHU, IMProvider.LARK],
    stage: str,
) -> None:
    rejection: dict[str, object] = {
        "code": 99991672,
        "data": {},
        "msg": "raw message with sanitized-app-secret",
        "error": {"permission_violations": [{"type": "action", "subject": "contact:contact.base:readonly"}]},
    }
    gateway = FakeSDKGateway()
    gateway.tenant_responses.append(rejection if stage == "tenant" else _tenant_response())
    if stage == "scope":
        gateway.scope_responses.append(rejection)
    if stage == "department":
        gateway.scope_responses.append(_scope_page())
        gateway.department_responses.append(rejection)

    result = _adapter(monkeypatch, provider, gateway).test_credentials()

    assert isinstance(result, CredentialTestFailure)
    assert result.provider_error_code == "99991672"
    assert result.missing_permissions == ("contact:contact.base:readonly",)
    assert "sanitized-app-secret" not in repr(result)


@pytest.mark.parametrize("provider", [IMProvider.FEISHU, IMProvider.LARK])
def test_credential_failure_preserves_token_endpoint_error_code(
    monkeypatch: pytest.MonkeyPatch, provider: Literal[IMProvider.FEISHU, IMProvider.LARK]
) -> None:
    gateway = FakeSDKGateway()
    gateway.tenant_responses.append(ObtainAccessTokenException("token rejected", 10014, "sanitized-app-secret"))

    result = _adapter(monkeypatch, provider, gateway).test_credentials()

    assert isinstance(result, CredentialTestFailure)
    assert result.provider_error_code == "10014"
    assert result.missing_permissions == ()
    assert "sanitized-app-secret" not in repr(result)


@pytest.mark.parametrize(
    "error_details", [None, {}, {"permission_violations": [{"type": "field", "subject": "user_id"}]}]
)
def test_credential_failure_does_not_infer_permissions_from_error_code(
    monkeypatch: pytest.MonkeyPatch, error_details: Mapping[str, object] | None
) -> None:
    gateway = FakeSDKGateway()
    gateway.tenant_responses.append({"code": 99991672, "error": error_details})

    result = _adapter(monkeypatch, IMProvider.FEISHU, gateway).test_credentials()

    assert isinstance(result, CredentialTestFailure)
    assert result.provider_error_code == "99991672"
    assert result.missing_permissions == ()


@pytest.mark.parametrize(
    "scope_responses",
    [
        [
            {
                "code": 0,
                "data": {
                    "department_ids": [],
                    "user_ids": [],
                    "has_more": True,
                },
            }
        ],
        [
            _scope_page(next_page_token="scope-repeat"),
            _scope_page(next_page_token="scope-repeat"),
        ],
        [
            _scope_page(next_page_token="scope-next"),
            {"code": 403, "msg": "sanitized rejection"},
        ],
        [
            _scope_page(next_page_token="scope-next"),
            RuntimeError("sanitized transport failure"),
        ],
    ],
    ids=("missing-token", "token-loop", "rejected-page", "transport-failure"),
)
@pytest.mark.parametrize("provider", [IMProvider.FEISHU, IMProvider.LARK])
def test_credentials_reject_incomplete_or_malformed_scope_pagination(
    provider: Literal[IMProvider.FEISHU, IMProvider.LARK],
    monkeypatch: pytest.MonkeyPatch,
    scope_responses: list[Mapping[str, object] | Exception],
) -> None:
    gateway = FakeSDKGateway()
    gateway.tenant_responses.append(_tenant_response())
    gateway.scope_responses.extend(scope_responses)
    adapter = _adapter(monkeypatch, provider, gateway)

    provider_rejection = any(isinstance(page, Mapping) and page.get("code") == 403 for page in scope_responses)
    execution_errors = [page for page in scope_responses if isinstance(page, Exception)]
    if provider_rejection:
        result = adapter.test_credentials()
        assert isinstance(result, CredentialTestFailure)
        assert result.kind is CredentialTestFailureKind.UNKNOWN
    else:
        expected_error = type(execution_errors[0]) if execution_errors else (IMProviderError, ValidationError)
        with pytest.raises(expected_error) as captured:
            adapter.test_credentials()
        if execution_errors:
            assert captured.value is execution_errors[0]
    assert not any(call[0] == "list_departments" for call in gateway.calls)


@pytest.mark.parametrize(
    "root_response",
    [
        RuntimeError("sanitized transport failure"),
        {"code": 403, "msg": "sanitized permission rejection"},
        {"code": 0, "data": None},
        {"code": 0, "data": {"items": [], "has_more": "false"}},
        {"code": 0, "data": {"items": [{}], "has_more": False}},
    ],
    ids=("transport-failure", "permission-rejection", "missing-data", "invalid-shape", "invalid-department"),
)
@pytest.mark.parametrize("provider", [IMProvider.FEISHU, IMProvider.LARK])
def test_credentials_require_authoritative_root_department_proof(
    provider: Literal[IMProvider.FEISHU, IMProvider.LARK],
    monkeypatch: pytest.MonkeyPatch,
    root_response: Mapping[str, object] | Exception,
) -> None:
    gateway = FakeSDKGateway()
    gateway.tenant_responses.append(_tenant_response())
    gateway.scope_responses.append(
        _scope_page(
            department_ids=["dept_first_level"],
            user_ids=["union_root_user"],
        )
    )
    gateway.department_responses.append(root_response)
    adapter = _adapter(monkeypatch, provider, gateway)

    if isinstance(root_response, Mapping) and root_response.get("code") == 403:
        result = adapter.test_credentials()
        assert isinstance(result, CredentialTestFailure)
        assert result.kind is CredentialTestFailureKind.UNKNOWN
    else:
        expected_error = (
            type(root_response) if isinstance(root_response, Exception) else (IMProviderError, ValidationError)
        )
        with pytest.raises(expected_error) as captured:
            adapter.test_credentials()
        if isinstance(root_response, Exception):
            assert captured.value is root_response
    assert gateway.calls[-1] == ("list_departments", ("0", None))


@pytest.mark.parametrize("provider", [IMProvider.FEISHU, IMProvider.LARK])
def test_directory_projects_avatar_from_captured_user(
    monkeypatch: pytest.MonkeyPatch,
    provider: Literal[IMProvider.FEISHU, IMProvider.LARK],
    mocker: MockerFixture,
) -> None:
    fixture = Path(__file__).parents[4] / "fixtures/im_provider/feishu_lark/sanitized_directory_user.json"
    gateway = FakeSDKGateway()
    gateway.user_responses.append(_page([json.loads(fixture.read_text())]))
    gateway.department_responses.append(_page([]))
    mocker.patch(
        "core.file.remote_fetcher.make_request",
        return_value=httpx.Response(
            200,
            headers={"Content-Type": "image/png"},
            content=b"avatar-image",
            request=httpx.Request("GET", "https://example.invalid/avatar_240.png"),
        ),
    )

    result = _adapter(monkeypatch, provider, gateway).directory.read_directory()

    assert isinstance(result, Directory)
    assert len(result.entries) == 1
    assert result.entries[0].avatar is not None
    assert result.entries[0].avatar.mime_type == "image/png"
    assert result.entries[0].avatar.data == b"avatar-image"


@pytest.mark.parametrize("avatar", [None, {}, {"avatar_240": " "}])
@pytest.mark.parametrize("provider", [IMProvider.FEISHU, IMProvider.LARK])
def test_directory_accepts_unavailable_avatar(
    monkeypatch: pytest.MonkeyPatch, avatar: object, provider: Literal[IMProvider.FEISHU, IMProvider.LARK]
) -> None:
    gateway = FakeSDKGateway()
    gateway.user_responses.append(_page([{"union_id": "union_user", "avatar": avatar}]))
    gateway.department_responses.append(_page([]))

    result = _adapter(monkeypatch, provider, gateway).directory.read_directory()

    assert isinstance(result, Directory)
    assert result.entries[0].avatar is None


@pytest.mark.parametrize("provider", [IMProvider.FEISHU, IMProvider.LARK])
def test_directory_downloads_avatars_in_bounded_batches(
    provider: Literal[IMProvider.FEISHU, IMProvider.LARK],
    monkeypatch: pytest.MonkeyPatch,
    mocker: MockerFixture,
) -> None:
    gateway = FakeSDKGateway()
    gateway.user_responses.append(
        _page(
            [
                {"union_id": f"user-{index}", "avatar": {"avatar_240": f"https://example.invalid/avatar/{index}"}}
                for index in range(10)
            ]
        )
    )
    gateway.department_responses.append(_page([]))
    first_batch = Barrier(8)
    lock = Lock()
    active = 0
    peak = 0

    def download(_method: str, url: str, **_kwargs: object) -> httpx.Response:
        nonlocal active, peak
        index = int(url.rsplit("/", 1)[1])
        with lock:
            active += 1
            peak = max(peak, active)
        try:
            if index < 8:
                first_batch.wait(timeout=5)
            return httpx.Response(
                200,
                headers={"Content-Type": "image/png"},
                content=f"photo-{index}".encode(),
                request=httpx.Request("GET", url),
            )
        finally:
            with lock:
                active -= 1

    mocker.patch("core.file.remote_fetcher.make_request", side_effect=download)

    result = _adapter(monkeypatch, provider, gateway).directory.read_directory()

    assert isinstance(result, Directory)
    assert peak == 8
    assert [entry.provider_user_id for entry in result.entries] == [f"user-{index}" for index in range(10)]
    assert [entry.avatar.data for entry in result.entries if entry.avatar is not None] == [
        f"photo-{index}".encode() for index in range(10)
    ]


@pytest.mark.parametrize(
    ("status", "content_type", "content", "missing"),
    [
        (404, "application/json", b"{}", True),
        (403, "application/json", b"{}", False),
        (500, "text/html", b"error", False),
        (200, "text/html", b"login page", False),
        (200, "image/png", b"", False),
    ],
)
@pytest.mark.parametrize("provider", [IMProvider.FEISHU, IMProvider.LARK])
def test_directory_handles_missing_avatar_and_rejects_failed_avatar_download(
    provider: Literal[IMProvider.FEISHU, IMProvider.LARK],
    monkeypatch: pytest.MonkeyPatch,
    mocker: MockerFixture,
    status: int,
    content_type: str,
    content: bytes,
    missing: bool,
) -> None:
    gateway = FakeSDKGateway()
    gateway.user_responses.append(
        _page(
            [
                {"union_id": "first"},
                {"union_id": "second", "avatar": {"avatar_240": "https://example.invalid/avatar.png"}},
            ]
        )
    )
    gateway.department_responses.append(_page([]))
    response = httpx.Response(
        status,
        headers={"Content-Type": content_type},
        content=content,
        request=httpx.Request("GET", "https://example.invalid/avatar.png"),
    )
    mocker.patch("core.file.remote_fetcher.make_request", return_value=response)

    result = _adapter(monkeypatch, provider, gateway).directory.read_directory()

    if missing:
        assert isinstance(result, Directory)
        assert len(result.entries) == 2
        assert result.entries[1].avatar is None
    else:
        assert isinstance(result, DirectoryReadFailure)
    assert response.is_closed


@pytest.mark.parametrize("provider", [IMProvider.FEISHU, IMProvider.LARK])
def test_directory_preserves_listing_profile_facts_and_missing_values(
    provider: Literal[IMProvider.FEISHU, IMProvider.LARK],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gateway = FakeSDKGateway()
    gateway.user_responses.append(
        _page(
            [
                {
                    "union_id": "union_enterprise",
                    "name": "Enterprise User",
                    "enterprise_email": "enterprise@example.invalid",
                    "email": "fallback@example.invalid",
                },
                {
                    "union_id": "union_fallback",
                    "name": " ",
                    "enterprise_email": " ",
                    "email": "fallback@example.invalid",
                },
                {"union_id": "union_withheld"},
            ]
        )
    )
    gateway.department_responses.append(_page([]))
    adapter = _adapter(monkeypatch, provider, gateway)

    result = adapter.directory.read_directory()

    assert result == Directory(
        (
            DirectoryEntry(
                ProviderUserId("union_enterprise"),
                "Enterprise User",
                "enterprise@example.invalid",
            ),
            DirectoryEntry(ProviderUserId("union_fallback"), None, "fallback@example.invalid"),
            DirectoryEntry(ProviderUserId("union_withheld"), None, None),
        )
    )


@pytest.mark.parametrize("provider", [IMProvider.FEISHU, IMProvider.LARK])
def test_directory_bfs_deduplicates_users_departments_and_topology_cycles(
    monkeypatch: pytest.MonkeyPatch,
    provider: Literal[IMProvider.FEISHU, IMProvider.LARK],
) -> None:
    gateway = IdentityAwareFakeSDKGateway()
    gateway.user_responses.extend(
        [
            _page(
                [
                    {
                        "union_id": "union_overlap",
                        "name": "First Observation",
                        "enterprise_email": "first@example.invalid",
                    },
                ],
                next_page_token="root-users-next",
            ),
            _page(
                [
                    {"union_id": "union_root", "name": "Root User"},
                    {"union_id": "union_withheld"},
                ],
            ),
            _page(
                [
                    {
                        "union_id": "union_overlap",
                        "name": "Later Observation",
                        "email": "later@example.invalid",
                    },
                    {"union_id": "union_child", "name": "Child User", "email": "child@example.invalid"},
                ]
            ),
        ]
    )
    gateway.department_responses.extend(
        [
            _page([{"open_department_id": "open_dept_child"}], next_page_token="root-departments-next"),
            _page([{"open_department_id": "open_dept_child"}]),
            _page([{"department_id": "0"}]),
        ]
    )
    adapter = _adapter(monkeypatch, provider, gateway)

    result = adapter.directory.read_directory()

    assert result == Directory(
        (
            DirectoryEntry(ProviderUserId("union_overlap"), "First Observation", "first@example.invalid"),
            DirectoryEntry(ProviderUserId("union_root"), "Root User", None),
            DirectoryEntry(ProviderUserId("union_withheld"), None, None),
            DirectoryEntry(ProviderUserId("union_child"), "Child User", "child@example.invalid"),
        )
    )
    assert gateway.calls == [
        ("list_users", ("0", "department_id", None)),
        ("list_users", ("0", "department_id", "root-users-next")),
        ("list_departments", ("0", "department_id", None)),
        ("list_departments", ("0", "department_id", "root-departments-next")),
        ("list_users", ("open_dept_child", "open_department_id", None)),
        ("list_departments", ("open_dept_child", "open_department_id", None)),
    ]
    assert not any(call[0] == "list_scope" for call in gateway.calls)


@pytest.mark.parametrize(
    "failure_case",
    [
        "user-rejected",
        "user-transport",
        "user-missing-token",
        "user-token-loop",
        "user-invalid-has-more",
        "department-rejected",
        "department-transport",
        "department-missing-token",
        "department-token-loop",
        "department-invalid-identity",
        "department-invalid-has-more",
    ],
)
@pytest.mark.parametrize("provider", [IMProvider.FEISHU, IMProvider.LARK])
def test_directory_rejects_incomplete_or_malformed_department_pages_without_partial_snapshot(
    provider: Literal[IMProvider.FEISHU, IMProvider.LARK],
    monkeypatch: pytest.MonkeyPatch,
    failure_case: str,
) -> None:
    gateway = FakeSDKGateway()
    if failure_case == "user-rejected":
        gateway.user_responses.append({"code": 403})
    elif failure_case == "user-transport":
        gateway.user_responses.append(RuntimeError("sanitized transport failure"))
    elif failure_case == "user-missing-token":
        gateway.user_responses.append({"code": 0, "data": {"items": [{"union_id": "union_partial"}], "has_more": True}})
    elif failure_case == "user-token-loop":
        gateway.user_responses.extend(
            [
                _page([{"union_id": "union_partial"}], next_page_token="users-repeat"),
                _page([], next_page_token="users-repeat"),
            ]
        )
    elif failure_case == "user-invalid-has-more":
        gateway.user_responses.append({"code": 0, "data": {"items": [], "has_more": "false"}})
    else:
        gateway.user_responses.append(_page([{"union_id": "union_partial", "name": "Partial User"}]))
        if failure_case == "department-rejected":
            gateway.department_responses.append({"code": 403})
        elif failure_case == "department-transport":
            gateway.department_responses.append(RuntimeError("sanitized transport failure"))
        elif failure_case == "department-missing-token":
            gateway.department_responses.append({"code": 0, "data": {"items": [], "has_more": True, "page_token": ""}})
        elif failure_case == "department-token-loop":
            gateway.department_responses.extend(
                [
                    _page([], next_page_token="departments-repeat"),
                    _page([], next_page_token="departments-repeat"),
                ]
            )
        elif failure_case == "department-invalid-identity":
            gateway.department_responses.append(_page([{}]))
        else:
            gateway.department_responses.append({"code": 0, "data": {"items": [], "has_more": "false"}})
    adapter = _adapter(monkeypatch, provider, gateway)

    result = adapter.directory.read_directory()

    assert isinstance(result, DirectoryReadFailure)
    assert "union_partial" not in result.reason
    assert "sanitized" not in result.reason


@pytest.mark.parametrize(
    "malformed_user",
    [
        {"open_id": "ou_sanitized_wrong_identity"},
        {"union_id": ""},
        {"union_id": ["union_sanitized_user"]},
    ],
)
@pytest.mark.parametrize("provider", [IMProvider.FEISHU, IMProvider.LARK])
def test_malformed_directory_identity_fails_without_partial_snapshot(
    provider: Literal[IMProvider.FEISHU, IMProvider.LARK],
    monkeypatch: pytest.MonkeyPatch,
    malformed_user: Mapping[str, object],
) -> None:
    gateway = FakeSDKGateway()
    gateway.user_responses.append(_page([{"union_id": "union_valid", "name": "Valid User"}, malformed_user]))
    adapter = _adapter(monkeypatch, provider, gateway)

    result = adapter.directory.read_directory()

    assert isinstance(result, DirectoryReadFailure)
    assert "union_valid" not in result.reason
    assert "ou_sanitized_wrong_identity" not in result.reason


@pytest.mark.parametrize("provider", [IMProvider.FEISHU, IMProvider.LARK])
def test_ambiguous_text_send_is_safe_and_never_replayed(
    monkeypatch: pytest.MonkeyPatch, provider: Literal[IMProvider.FEISHU, IMProvider.LARK]
) -> None:
    gateway = FakeSDKGateway()
    gateway.tenant_responses.append(_tenant_response())
    gateway.create_responses.append(RuntimeError("sensitive raw provider response"))
    adapter = _adapter(monkeypatch, provider, gateway)

    result = adapter.messaging.send_text(ProviderUserId("union_sanitized_user"), "Rendered text")

    assert isinstance(result, MessageSendingError)
    assert "sensitive raw provider response" not in result.reason
    assert len([call for call in gateway.calls if call[0] == "create_message"]) == 1


@pytest.mark.parametrize("provider", [IMProvider.FEISHU, IMProvider.LARK])
def test_explicit_text_rejection_is_safe_and_attempted_once(
    monkeypatch: pytest.MonkeyPatch,
    provider: Literal[IMProvider.FEISHU, IMProvider.LARK],
    caplog: pytest.LogCaptureFixture,
) -> None:
    gateway = FakeSDKGateway()
    gateway.tenant_responses.append(_tenant_response())
    gateway.create_responses.append({"code": 230001, "msg": "sanitized rejection"})
    adapter = _adapter(monkeypatch, provider, gateway)

    result = adapter.messaging.send_text(ProviderUserId("union_sanitized_user"), "Rendered text")

    assert isinstance(result, MessageSendingError)
    assert "sanitized rejection" not in result.reason
    assert "provider_error_code=230001" in caplog.text
    assert "sanitized rejection" not in caplog.text
    assert len([call for call in gateway.calls if call[0] == "create_message"]) == 1


@pytest.mark.parametrize("input_type", ["file", "file-list", "date", "datetime"])
@pytest.mark.parametrize("provider", [IMProvider.FEISHU, IMProvider.LARK])
def test_file_controls_make_whole_card_unrepresentable_without_mutation(
    provider: Literal[IMProvider.FEISHU, IMProvider.LARK],
    monkeypatch: pytest.MonkeyPatch,
    input_type: str,
) -> None:
    gateway = FakeSDKGateway()
    adapter = _adapter(monkeypatch, provider, gateway)
    intent = _intent(input_type)

    assessment = adapter.dynamic_card_messaging.assess(intent)

    assert assessment.representable is False
    with pytest.raises(DynamicCardMessagingError):
        adapter.dynamic_card_messaging.send_card(
            ProviderUserId("union_sanitized_user"),
            intent,
            CorrelationToken("opaque-correlation-token"),
        )
    assert not gateway.calls


@pytest.mark.parametrize(
    ("provider_response", "expected_stage"),
    [
        ({"code": 230001, "msg": "sensitive provider rejection"}, "provider-response"),
        (RuntimeError("sensitive SDK exception"), "create-message"),
        ({"code": 0, "data": {"message_id": ""}}, "response-validation"),
    ],
)
@pytest.mark.parametrize("provider", [IMProvider.FEISHU, IMProvider.LARK])
def test_card_send_logs_only_the_safe_acceptance_failure_stage(
    provider: Literal[IMProvider.FEISHU, IMProvider.LARK],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    provider_response: Mapping[str, object] | Exception,
    expected_stage: str,
) -> None:
    gateway = FakeSDKGateway()
    gateway.tenant_responses.append(_tenant_response())
    gateway.create_responses.append(provider_response)
    adapter = _adapter(monkeypatch, provider, gateway)

    result = adapter.dynamic_card_messaging.send_card(
        ProviderUserId("union_sanitized_user"),
        _intent(),
        CorrelationToken("synthetic-correlation-token"),
    )

    assert result == MessageSendingError(f"{provider.name.title()} card acceptance could not be confirmed.")
    assert len([call for call in gateway.calls if call[0] == "create_message"]) == 1
    expected_message = f"Feishu/Lark card acceptance failed at {expected_stage} stage"
    if expected_stage == "provider-response":
        expected_message += ": provider_error_code=230001"
    assert any(
        record.name == adapter_module.__name__ and record.getMessage() == expected_message for record in caplog.records
    )
    assert "sensitive provider rejection" not in caplog.text
    assert "sensitive SDK exception" not in caplog.text


def test_cross_provider_reference_is_invalid_without_mutation(monkeypatch: pytest.MonkeyPatch) -> None:
    source_gateway = FakeSDKGateway()
    source_gateway.tenant_responses.append(_tenant_response())
    source_gateway.create_responses.append({"code": 0, "data": {"message_id": "om_sanitized_card"}})
    source = _adapter(monkeypatch, IMProvider.FEISHU, source_gateway)
    accepted = source.dynamic_card_messaging.send_card(
        ProviderUserId("union_sanitized_user"),
        _intent(),
        CorrelationToken("opaque-correlation-token"),
    )
    assert isinstance(accepted, MessageAccepted)
    lark_gateway = FakeSDKGateway()
    lark = _adapter(monkeypatch, IMProvider.LARK, lark_gateway)

    result = lark.dynamic_card_messaging.replace_with_static(
        accepted.locator,
        StaticCardIntent("Submitted"),
    )

    assert isinstance(result, ReplacementError)
    assert result.kind is ReplacementErrorKind.INVALID_REFERENCE
    assert not lark_gateway.calls


@pytest.mark.parametrize("provider", [IMProvider.FEISHU, IMProvider.LARK])
def test_reference_rejects_redundant_base64_padding_without_message_mutation(
    monkeypatch: pytest.MonkeyPatch,
    provider: Literal[IMProvider.FEISHU, IMProvider.LARK],
) -> None:
    reference = _accepted_card_reference(monkeypatch, provider)

    _assert_invalid_reference_without_mutation(monkeypatch, provider, f"{str(reference)}=")


@pytest.mark.parametrize("provider_code", [230001, 230011, 230020])
@pytest.mark.parametrize("provider", [IMProvider.FEISHU, IMProvider.LARK])
def test_provider_stale_reference_is_classified_without_replay(
    provider: Literal[IMProvider.FEISHU, IMProvider.LARK],
    monkeypatch: pytest.MonkeyPatch,
    provider_code: int,
) -> None:
    source_gateway = FakeSDKGateway()
    source_gateway.tenant_responses.append(_tenant_response())
    source_gateway.create_responses.append({"code": 0, "data": {"message_id": "om_sanitized_card"}})
    source = _adapter(monkeypatch, provider, source_gateway)
    accepted = source.dynamic_card_messaging.send_card(
        ProviderUserId("union_sanitized_user"),
        _intent(),
        CorrelationToken("opaque-correlation-token"),
    )
    assert isinstance(accepted, MessageAccepted)
    replacement_gateway = FakeSDKGateway()
    replacement_gateway.tenant_responses.append(_tenant_response())
    replacement_gateway.patch_responses.append({"code": provider_code, "msg": "sanitized stale response"})
    replacement = _adapter(monkeypatch, provider, replacement_gateway)

    result = replacement.dynamic_card_messaging.replace_with_static(
        accepted.locator,
        StaticCardIntent("Submitted"),
    )

    assert isinstance(result, ReplacementError)
    assert result.kind is ReplacementErrorKind.STALE_REFERENCE
    assert "sanitized stale response" not in result.reason
    assert len([call for call in replacement_gateway.calls if call[0] == "patch_message"]) == 1


@pytest.mark.parametrize("provider", [IMProvider.FEISHU, IMProvider.LARK])
def test_root_close_blocks_new_capability_access_without_invalidating_created_handler(
    provider: Literal[IMProvider.FEISHU, IMProvider.LARK],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter = _adapter(monkeypatch, provider, FakeSDKGateway())
    directory = adapter.directory

    adapter.close()
    adapter.close()

    with pytest.raises(RuntimeError, match="closed"):
        _ = adapter.directory
    assert directory is not None
