"""Verify run-granted material admission with actual UploadFile rows and no delivery effects."""

from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import delete, event, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from adapters.agent_call_material_access import RuntimeCallMaterialAccess
from models.enums import CreatorUserRole
from models.model import UploadFile
from models.tools import ToolFile
from services.agent_calls.contracts import ParentScope, ParentSurface, PrincipalKind, Target, TargetKind
from tests.helpers.unit.model_factories import make_upload_file

SCOPE = ParentScope(
    tenant_id="11111111-1111-1111-1111-111111111111",
    app_id="22222222-2222-2222-2222-222222222222",
    root_run_id="33333333-3333-3333-3333-333333333333",
    parent_run_id="44444444-4444-4444-4444-444444444444",
    parent_agent_id="55555555-5555-5555-5555-555555555555",
    principal_kind=PrincipalKind.END_USER,
    principal_id="66666666-6666-6666-6666-666666666666",
    surface=ParentSurface.AGENT_APP,
    conversation_id="77777777-7777-7777-7777-777777777777",
)
TARGET = Target(TargetKind.DIFY, "88888888-8888-8888-8888-888888888888")
GENERIC_FILE_MODES = ("text/plain", "application/octet-stream")


def _upload(
    sessions: sessionmaker[Session],
    *,
    tenant_id: str = SCOPE.tenant_id,
    name: str = "input.txt",
    extension: str = "txt",
    media_type: str = "text/plain",
    size: int = 10,
) -> str:
    """Persist a shared/default upload whose creator differs from the runtime principal."""
    file_id = str(uuid4())
    with sessions.begin() as session:
        session.add(
            make_upload_file(
                file_id=file_id,
                tenant_id=tenant_id,
                name=name,
                extension=extension,
                mime_type=media_type,
                size=size,
                created_by="99999999-9999-9999-9999-999999999999",
                created_by_role=CreatorUserRole.ACCOUNT,
            )
        )
    return file_id


@contextmanager
def _queries(sessions: sessionmaker[Session]) -> Generator[list[str]]:
    """Observe all database operations inside one admission check."""
    statements: list[str] = []

    def record(
        _connection: object, _cursor: object, statement: str, _parameters: object, _context: object, _executemany: bool
    ) -> None:
        statements.append(statement)

    engine = sessions.kw["bind"]
    event.listen(engine, "before_cursor_execute", record)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", record)


@pytest.mark.parametrize("surface", list(ParentSurface))
@pytest.mark.parametrize("principal_kind", list(PrincipalKind))
@pytest.mark.parametrize("target_kind", [TargetKind.DIFY, TargetKind.TEMPORARY])
def test_native_and_temporary_upload_grants_work_for_both_parent_surfaces(
    sqlite_session_factory: sessionmaker[Session],
    surface: ParentSurface,
    principal_kind: PrincipalKind,
    target_kind: TargetKind,
) -> None:
    scope = replace(
        SCOPE,
        surface=surface,
        principal_kind=principal_kind,
        conversation_id=SCOPE.conversation_id if surface == ParentSurface.AGENT_APP else None,
        workflow_run_id=SCOPE.root_run_id if surface == ParentSurface.WORKFLOW else None,
        parent_node_execution_id=SCOPE.parent_run_id if surface == ParentSurface.WORKFLOW else None,
    )
    file_id = _upload(sqlite_session_factory)
    adapter = RuntimeCallMaterialAccess(session_factory=sqlite_session_factory)
    with _queries(sqlite_session_factory) as statements:
        assert (
            adapter.check_materials(
                scope,
                Target(target_kind, TARGET.id),
                (file_id,),
                granted_upload_ids=frozenset({file_id}),
                input_modes=GENERIC_FILE_MODES,
            )
            is None
        )
    assert len(statements) == 1
    assert "upload_files" in statements[0]
    with sqlite_session_factory() as session:
        upload = session.get_one(UploadFile, file_id)
        assert upload.used is False
        assert upload.used_by is None


def test_same_workspace_file_or_owner_identity_cannot_replace_an_explicit_run_grant(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    file_id = _upload(sqlite_session_factory)
    with sqlite_session_factory.begin() as session:
        upload = session.get_one(UploadFile, file_id)
        upload.created_by_role = CreatorUserRole.END_USER
        upload.created_by = SCOPE.principal_id
    adapter = RuntimeCallMaterialAccess(session_factory=sqlite_session_factory)
    with _queries(sqlite_session_factory) as statements:
        assert (
            adapter.check_materials(
                SCOPE, TARGET, (file_id,), granted_upload_ids=frozenset(), input_modes=GENERIC_FILE_MODES
            )
            == "material_scope_unavailable"
        )
    assert len(statements) == 1
    assert "agent_call_parent_runs" in statements[0]


@pytest.mark.parametrize("foreign", [False, True], ids=["deleted", "cross-tenant"])
def test_current_tenant_and_existence_are_rechecked_even_with_a_trusted_input_grant(
    sqlite_session_factory: sessionmaker[Session], foreign: bool
) -> None:
    file_id = _upload(sqlite_session_factory, tenant_id=str(uuid4()) if foreign else SCOPE.tenant_id)
    if not foreign:
        with sqlite_session_factory.begin() as session:
            session.execute(delete(UploadFile).where(UploadFile.id == file_id))
    adapter = RuntimeCallMaterialAccess(session_factory=sqlite_session_factory)
    assert (
        adapter.check_materials(
            SCOPE, TARGET, (file_id,), granted_upload_ids=frozenset({file_id}), input_modes=GENERIC_FILE_MODES
        )
        == "material_not_available"
    )


def test_revoked_run_grant_is_not_replaced_by_past_material_admission(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    file_id = _upload(sqlite_session_factory)
    adapter = RuntimeCallMaterialAccess(session_factory=sqlite_session_factory)
    assert (
        adapter.check_materials(
            SCOPE, TARGET, (file_id,), granted_upload_ids=frozenset({file_id}), input_modes=GENERIC_FILE_MODES
        )
        is None
    )
    assert (
        adapter.check_materials(
            SCOPE, TARGET, (file_id,), granted_upload_ids=frozenset(), input_modes=GENERIC_FILE_MODES
        )
        == "material_scope_unavailable"
    )


@pytest.mark.parametrize("modes", [("image/jpeg",), ("image/*",)])
def test_media_modes_use_current_stored_mime_and_existing_alias_rules(
    sqlite_session_factory: sessionmaker[Session], modes: tuple[str, ...]
) -> None:
    file_id = _upload(sqlite_session_factory, name="photo.jpg", extension="jpg", media_type="image/jpg; quality=1")
    adapter = RuntimeCallMaterialAccess(session_factory=sqlite_session_factory)
    assert (
        adapter.check_materials(SCOPE, TARGET, (file_id,), granted_upload_ids=frozenset({file_id}), input_modes=modes)
        is None
    )


@pytest.mark.parametrize("modes", [None, (), ("application/pdf",)])
def test_missing_or_incompatible_target_modes_refuse_materials(
    sqlite_session_factory: sessionmaker[Session], modes: tuple[str, ...] | None
) -> None:
    file_id = _upload(sqlite_session_factory)
    adapter = RuntimeCallMaterialAccess(session_factory=sqlite_session_factory)
    expected = "material_media_unavailable" if not modes else "material_media_not_supported"
    assert (
        adapter.check_materials(SCOPE, TARGET, (file_id,), granted_upload_ids=frozenset({file_id}), input_modes=modes)
        == expected
    )


@pytest.mark.parametrize("stored_mime", [None, "", "not-a-mime", "*/*"])
def test_missing_or_malformed_stored_mime_never_falls_back_to_a_filename_guess(
    sqlite_session_factory: sessionmaker[Session], stored_mime: str | None
) -> None:
    file_id = _upload(sqlite_session_factory)
    with sqlite_session_factory.begin() as session:
        session.execute(
            text("UPDATE upload_files SET mime_type = :mime_type WHERE id = :file_id"),
            {"file_id": file_id, "mime_type": stored_mime},
        )
    assert (
        RuntimeCallMaterialAccess(session_factory=sqlite_session_factory).check_materials(
            SCOPE, TARGET, (file_id,), granted_upload_ids=frozenset({file_id}), input_modes=("*/*",)
        )
        == "material_metadata_unavailable"
    )


def test_native_plain_task_text_does_not_authorize_an_uploaded_text_file(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    file_id = _upload(sqlite_session_factory)
    assert (
        RuntimeCallMaterialAccess(session_factory=sqlite_session_factory).check_materials(
            SCOPE, TARGET, (file_id,), granted_upload_ids=frozenset({file_id}), input_modes=("text/plain",)
        )
        == "material_media_not_supported"
    )


@pytest.mark.parametrize("surface", list(ParentSurface))
def test_temporary_without_its_own_card_inherits_trusted_parent_inputs_and_platform_limits(
    sqlite_session_factory: sessionmaker[Session], surface: ParentSurface
) -> None:
    file_id = _upload(sqlite_session_factory, name="document.pdf", extension="pdf", media_type="application/pdf")
    scope = replace(SCOPE, surface=surface)
    adapter = RuntimeCallMaterialAccess(session_factory=sqlite_session_factory)
    target = Target(TargetKind.TEMPORARY, TARGET.id)
    assert (
        adapter.check_materials(scope, target, (file_id,), granted_upload_ids=frozenset({file_id}), input_modes=None)
        is None
    )
    assert (
        adapter.check_materials(scope, target, (file_id,), granted_upload_ids=frozenset(), input_modes=None)
        == "material_scope_unavailable"
    )


def test_size_and_blocked_extension_gates_use_current_deployment_policy(
    sqlite_session_factory: sessionmaker[Session], config_overrides: Callable[..., None]
) -> None:
    config_overrides(
        UPLOAD_IMAGE_FILE_SIZE_LIMIT=1, UPLOAD_FILE_SIZE_LIMIT=2, inner_upload_file_extension_blacklist="exe"
    )
    image = _upload(sqlite_session_factory, name="renamed.txt", media_type="image/png", size=1024 * 1024 + 1)
    blocked = _upload(sqlite_session_factory, name="command.exe", extension="exe")
    adapter = RuntimeCallMaterialAccess(session_factory=sqlite_session_factory)
    assert (
        adapter.check_materials(
            SCOPE, TARGET, (image,), granted_upload_ids=frozenset({image}), input_modes=("image/png",)
        )
        == "material_size_exceeded"
    )
    assert (
        adapter.check_materials(
            SCOPE, TARGET, (blocked,), granted_upload_ids=frozenset({blocked}), input_modes=GENERIC_FILE_MODES
        )
        == "material_type_not_supported"
    )


def test_tool_file_identity_is_never_guessed_from_a_material_uuid(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        tool = ToolFile(
            tenant_id=SCOPE.tenant_id,
            user_id=SCOPE.principal_id,
            conversation_id=SCOPE.conversation_id,
            file_key="private-tool-output",
            mimetype="text/plain",
            name="output.txt",
            size=10,
        )
        session.add(tool)
        session.flush()
        tool_id = tool.id
    with _queries(sqlite_session_factory) as statements:
        assert (
            RuntimeCallMaterialAccess(session_factory=sqlite_session_factory).check_materials(
                SCOPE, TARGET, (tool_id,), granted_upload_ids=frozenset({tool_id}), input_modes=GENERIC_FILE_MODES
            )
            == "material_not_available"
        )
    assert all("tool_files" not in statement for statement in statements)


@pytest.mark.parametrize("reference", ["https://example.test/private", "/sandbox/input.txt", "not-a-uuid"])
def test_untyped_paths_or_urls_are_not_material_authority(
    sqlite_session_factory: sessionmaker[Session], reference: str
) -> None:
    with _queries(sqlite_session_factory) as statements:
        assert (
            RuntimeCallMaterialAccess(session_factory=sqlite_session_factory).check_materials(
                SCOPE, TARGET, (reference,), granted_upload_ids=frozenset({reference}), input_modes=("*/*",)
            )
            == "invalid_material_reference"
        )
    assert statements == []


def test_external_materials_are_refused_before_any_database_or_delivery_io(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    file_id = str(uuid4())
    with _queries(sqlite_session_factory) as statements:
        assert (
            RuntimeCallMaterialAccess(session_factory=sqlite_session_factory).check_materials(
                SCOPE,
                Target(TargetKind.EXTERNAL, TARGET.id),
                (file_id,),
                granted_upload_ids=frozenset({file_id}),
                input_modes=("*/*",),
            )
            == "external_material_policy_unavailable"
        )
    assert statements == []


@pytest.mark.parametrize("kind", list(TargetKind))
def test_empty_materials_do_not_claim_or_create_any_file_authority(
    sqlite_session_factory: sessionmaker[Session], kind: TargetKind
) -> None:
    with _queries(sqlite_session_factory) as statements:
        assert (
            RuntimeCallMaterialAccess(session_factory=sqlite_session_factory).check_materials(
                SCOPE, Target(kind, TARGET.id), (), granted_upload_ids=frozenset(), input_modes=None
            )
            is None
        )
    assert statements == []


def test_database_failure_returns_a_safe_unavailable_reason(sqlite_session_factory: sessionmaker[Session]) -> None:
    file_id = _upload(sqlite_session_factory)

    def fail_query(
        _connection: object, _cursor: object, statement: str, _parameters: object, _context: object, _executemany: bool
    ) -> None:
        if "FROM upload_files" in statement:
            raise OperationalError("material query unavailable", {}, RuntimeError("Sensitive infrastructure detail"))

    engine = sqlite_session_factory.kw["bind"]
    event.listen(engine, "before_cursor_execute", fail_query)
    try:
        reason = RuntimeCallMaterialAccess(session_factory=sqlite_session_factory).check_materials(
            SCOPE, TARGET, (file_id,), granted_upload_ids=frozenset({file_id}), input_modes=GENERIC_FILE_MODES
        )
    finally:
        event.remove(engine, "before_cursor_execute", fail_query)
    assert reason == "material_check_unavailable"
