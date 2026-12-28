"""Definition edits of an app draft on SQLite."""

import base64
import json
from collections.abc import Iterator
from dataclasses import dataclass
from typing import override

import pytest
from Crypto.PublicKey import RSA
from sqlalchemy import Engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from core.helper import encrypter
from extensions.ext_key_provider import key_provider_manager
from factories import variable_factory
from libs import gmpy2_pkcs10aep_cipher
from libs.key_providers.rsa_key_provider import RSAKeyProvider, _TenantPublicKey
from models.workflow import Workflow
from repositories.app.draft_definition_repository import SQLAlchemyAppDraftDefinitionRepository
from services.app.draft_definition_contracts import DraftDefinitionTarget, VariableDefinition
from services.app.draft_definition_errors import AppDraftMissingError, InvalidVariableDefinitionError
from tests.helpers.unit.model_factories import make_tenant, make_workflow

TARGET = DraftDefinitionTarget(workspace_id="tenant-1", app_id="app-1", editor_id="editor-1")


def _definition(variable_id: str, name: str, value: str = "v") -> VariableDefinition:
    return {"id": variable_id, "name": name, "value_type": "string", "value": value}


@pytest.fixture
def repository(sqlite_session_factory: sessionmaker[Session]) -> SQLAlchemyAppDraftDefinitionRepository:
    return SQLAlchemyAppDraftDefinitionRepository(session_factory=sqlite_session_factory)


@pytest.fixture
def draft(sqlite_session_factory: sessionmaker[Session]) -> sessionmaker[Session]:
    """A draft that defines conversation variable ``topic`` and environment variables A, B and C."""
    workflow = make_workflow(
        tenant_id=TARGET.workspace_id,
        app_id=TARGET.app_id,
        created_by="creator-1",
        conversation_variables=[
            variable_factory.build_conversation_variable_from_mapping(_definition("conversation-1", "topic"))
        ],
        environment_variables=[
            variable_factory.build_environment_variable_from_mapping(_definition(variable_id, name))
            for variable_id, name in (("a", "A"), ("b", "B"), ("c", "C"))
        ],
    )
    with sqlite_session_factory.begin() as session:
        session.add(workflow)
    return sqlite_session_factory


def _stored(session_factory: sessionmaker[Session]) -> Workflow:
    with session_factory() as session:
        workflow = session.scalar(select(Workflow).where(Workflow.app_id == TARGET.app_id))
        if workflow is None:
            raise LookupError("draft workflow is missing")
        return workflow


def _environment(session_factory: sessionmaker[Session]) -> list[tuple[str, str, object]]:
    return [(variable.id, variable.name, variable.value) for variable in _stored(session_factory).environment_variables]


def test_conversation_variables_are_replaced_and_the_editor_is_recorded(
    repository: SQLAlchemyAppDraftDefinitionRepository, draft: sessionmaker[Session]
) -> None:
    repository.replace_conversation_variables(TARGET, [_definition("conversation-2", "language", "en")])

    workflow = _stored(draft)
    assert [(variable.id, variable.name, variable.value) for variable in workflow.conversation_variables] == [
        ("conversation-2", "language", "en")
    ]
    assert workflow.updated_by == "editor-1"
    assert workflow.updated_at is not None


def test_environment_variables_are_replaced_as_a_whole(
    repository: SQLAlchemyAppDraftDefinitionRepository, draft: sessionmaker[Session]
) -> None:
    repository.replace_environment_variables(TARGET, [_definition("d", "D", "new")])

    assert _environment(draft) == [("d", "D", "new")]
    assert _stored(draft).updated_by == "editor-1"


def test_a_replacement_environment_variable_needs_an_identifier(
    repository: SQLAlchemyAppDraftDefinitionRepository, draft: sessionmaker[Session]
) -> None:
    with pytest.raises(InvalidVariableDefinitionError, match="environment variable require a unique id"):
        repository.replace_environment_variables(TARGET, [_definition("", "D")])

    assert [variable_id for variable_id, _, _ in _environment(draft)] == ["a", "b", "c"]


def test_an_environment_patch_keeps_untouched_variables_and_their_order(
    repository: SQLAlchemyAppDraftDefinitionRepository, draft: sessionmaker[Session]
) -> None:
    repository.patch_environment_variables(TARGET, [_definition("d", "D"), _definition("b", "B", "changed")], ["c"])

    assert _environment(draft) == [("a", "A", "v"), ("b", "B", "changed"), ("d", "D", "v")]
    assert _stored(draft).updated_by == "editor-1"


def test_a_rejected_environment_patch_leaves_the_draft_unchanged(
    repository: SQLAlchemyAppDraftDefinitionRepository, draft: sessionmaker[Session]
) -> None:
    with pytest.raises(InvalidVariableDefinitionError, match="Environment variable names must be unique"):
        repository.patch_environment_variables(TARGET, [_definition("d", "A")], [])

    assert _environment(draft) == [("a", "A", "v"), ("b", "B", "v"), ("c", "C", "v")]
    assert _stored(draft).updated_by is None


def test_a_malformed_definition_is_rejected_before_the_draft_is_read(
    repository: SQLAlchemyAppDraftDefinitionRepository,
) -> None:
    malformed: VariableDefinition = {"id": "d", "name": "D", "value": "v"}

    with pytest.raises(InvalidVariableDefinitionError):
        repository.replace_conversation_variables(TARGET, [malformed])
    with pytest.raises(InvalidVariableDefinitionError):
        repository.replace_environment_variables(TARGET, [malformed])
    with pytest.raises(InvalidVariableDefinitionError):
        repository.patch_environment_variables(TARGET, [malformed], [])


@pytest.mark.parametrize(
    "target",
    [
        DraftDefinitionTarget(workspace_id="tenant-1", app_id="app-2", editor_id="editor-1"),
        DraftDefinitionTarget(workspace_id="tenant-2", app_id="app-1", editor_id="editor-1"),
    ],
    ids=["app without a draft", "draft of another workspace"],
)
def test_an_edit_needs_the_draft_workflow_of_the_app_in_the_workspace(
    repository: SQLAlchemyAppDraftDefinitionRepository, draft: sessionmaker[Session], target: DraftDefinitionTarget
) -> None:
    with pytest.raises(AppDraftMissingError):
        repository.replace_conversation_variables(target, [])
    with pytest.raises(AppDraftMissingError):
        repository.replace_environment_variables(target, [])
    with pytest.raises(AppDraftMissingError):
        repository.patch_environment_variables(target, [], [])

    assert [variable_id for variable_id, _, _ in _environment(draft)] == ["a", "b", "c"]


def test_a_published_version_is_never_edited(
    repository: SQLAlchemyAppDraftDefinitionRepository, sqlite_session_factory: sessionmaker[Session]
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(make_workflow(tenant_id=TARGET.workspace_id, app_id=TARGET.app_id, version="2026-01-01"))

    with pytest.raises(AppDraftMissingError):
        repository.replace_environment_variables(TARGET, [_definition("d", "D")])


@dataclass
class _Connections:
    """How many database connections are checked out, and the most that were out at once."""

    current: int = 0
    peak: int = 0

    def checked_out(self, *_: object) -> None:
        self.current += 1
        self.peak = max(self.peak, self.current)

    def checked_in(self, *_: object) -> None:
        self.current -= 1


class _RecordingRSAKeyProvider(RSAKeyProvider):
    """The default key provider, recording each key lookup and decrypting with an in-memory key."""

    def __init__(self, private_key: RSA.RsaKey) -> None:
        self.lookups: list[str] = []
        self._private_key = private_key

    @override
    def get_encrypt_encoding(self, tenant_id: str) -> _TenantPublicKey:
        self.lookups.append(tenant_id)
        return super().get_encrypt_encoding(tenant_id)

    @override
    def get_decrypt_decoding(self, tenant_id: str) -> tuple[RSA.RsaKey, object]:
        del tenant_id
        return self._private_key, gmpy2_pkcs10aep_cipher.new(self._private_key)

    @override
    def decrypt(self, tenant_id: str, encrypted_text: bytes) -> str:
        return self.decrypt_with_decoding(encrypted_text, self.get_decrypt_decoding(tenant_id))


@dataclass(frozen=True)
class _SecretWorkspace:
    """A workspace encrypted by the default key provider, with the key that reads its secrets."""

    private_key: RSA.RsaKey
    connections: _Connections
    key_lookups: list[str]

    def stored_names(self, session_factory: sessionmaker[Session]) -> list[str]:
        return list(json.loads(_stored(session_factory)._environment_variables))

    def stored_ciphertext(self, session_factory: sessionmaker[Session], name: str) -> str:
        raw_value = json.loads(_stored(session_factory)._environment_variables)[name]["value"]
        assert isinstance(raw_value, str)
        return raw_value

    def stored_secret(self, session_factory: sessionmaker[Session], name: str) -> str:
        encrypted = base64.b64decode(self.stored_ciphertext(session_factory, name))
        decoding = (self.private_key, gmpy2_pkcs10aep_cipher.new(self.private_key))
        return RSAKeyProvider().decrypt_with_decoding(encrypted, decoding)


@pytest.fixture
def secret_workspace(
    draft: sessionmaker[Session], sqlite_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> Iterator[_SecretWorkspace]:
    private_key = RSA.generate(2048)
    with draft.begin() as session:
        session.add(
            make_tenant(tenant_id=TARGET.workspace_id, encrypt_public_key=private_key.publickey().export_key().decode())
        )
    provider = _RecordingRSAKeyProvider(private_key)
    monkeypatch.setattr(key_provider_manager, "_provider", provider)
    connections = _Connections()
    event.listen(sqlite_engine, "checkout", connections.checked_out)
    event.listen(sqlite_engine, "checkin", connections.checked_in)
    yield _SecretWorkspace(private_key=private_key, connections=connections, key_lookups=provider.lookups)
    event.remove(sqlite_engine, "checkout", connections.checked_out)
    event.remove(sqlite_engine, "checkin", connections.checked_in)


def _secret(variable_id: str, name: str, value: str) -> VariableDefinition:
    return {"id": variable_id, "name": name, "value_type": "secret", "value": value}


def test_replacing_with_a_secret_encrypts_it_on_one_database_connection(
    repository: SQLAlchemyAppDraftDefinitionRepository, draft: sessionmaker[Session], secret_workspace: _SecretWorkspace
) -> None:
    repository.replace_environment_variables(TARGET, [_secret("s", "TOKEN", "hunter2")])

    assert secret_workspace.connections.peak == 1
    assert secret_workspace.stored_secret(draft, "TOKEN") == "hunter2"


def test_patching_in_a_secret_encrypts_it_on_one_database_connection(
    repository: SQLAlchemyAppDraftDefinitionRepository, draft: sessionmaker[Session], secret_workspace: _SecretWorkspace
) -> None:
    repository.patch_environment_variables(TARGET, [_secret("s", "TOKEN", "hunter2")], [])

    assert secret_workspace.connections.peak == 1
    assert secret_workspace.stored_secret(draft, "TOKEN") == "hunter2"
    assert secret_workspace.stored_names(draft) == ["A", "B", "C", "TOKEN"]


def test_replacing_without_a_secret_looks_no_key_up(
    repository: SQLAlchemyAppDraftDefinitionRepository, secret_workspace: _SecretWorkspace
) -> None:
    repository.replace_environment_variables(TARGET, [_definition("d", "D", "new")])
    assert secret_workspace.key_lookups == []

    repository.replace_environment_variables(TARGET, [_secret("s", "TOKEN", "hunter2")])
    assert secret_workspace.key_lookups == [TARGET.workspace_id]


def test_masked_secret_preserves_stored_secret_on_replace_and_patch(
    repository: SQLAlchemyAppDraftDefinitionRepository, draft: sessionmaker[Session], secret_workspace: _SecretWorkspace
) -> None:
    repository.replace_environment_variables(TARGET, [_secret("s", "TOKEN", "hunter2"), _definition("a", "A", "one")])
    original_ciphertext = secret_workspace.stored_ciphertext(draft, "TOKEN")

    repository.replace_environment_variables(
        TARGET,
        [
            {
                "id": "s",
                "name": "API_TOKEN",
                "description": "updated",
                "value_type": "secret",
                "value": encrypter.full_mask_token(),
            },
            _definition("a", "A", "one"),
            _definition("b", "B", "two"),
        ],
    )
    assert secret_workspace.stored_ciphertext(draft, "API_TOKEN") == original_ciphertext
    assert secret_workspace.stored_secret(draft, "API_TOKEN") == "hunter2"

    repository.patch_environment_variables(
        TARGET,
        [
            {
                "id": "s",
                "name": "API_TOKEN",
                "description": "patched",
                "value_type": "secret",
                "value": encrypter.full_mask_token(),
            },
            _definition("c", "C", "three"),
        ],
        [],
    )
    assert secret_workspace.stored_ciphertext(draft, "API_TOKEN") == original_ciphertext
    assert secret_workspace.stored_secret(draft, "API_TOKEN") == "hunter2"
    assert secret_workspace.stored_names(draft) == ["API_TOKEN", "A", "B", "C"]

    repository.patch_environment_variables(TARGET, [_secret("s", "API_TOKEN", "rotated")], [])
    assert secret_workspace.stored_secret(draft, "API_TOKEN") == "rotated"


def test_non_secret_variable_keeps_literal_mask_value(
    repository: SQLAlchemyAppDraftDefinitionRepository, draft: sessionmaker[Session]
) -> None:
    mask = encrypter.full_mask_token()
    repository.replace_environment_variables(TARGET, [_definition("a", "STARS", mask)])
    assert _environment(draft) == [("a", "STARS", mask)]

    repository.patch_environment_variables(TARGET, [_definition("b", "MORE_STARS", mask)], [])
    assert _environment(draft) == [("a", "STARS", mask), ("b", "MORE_STARS", mask)]
