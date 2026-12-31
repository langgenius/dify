"""
Integration tests for Conversation.inputs and Message.inputs tenant resolution.

Migrated from unit_tests/models/test_model.py, replacing db.session.scalar monkeypatching
with real App and UploadFile rows in PostgreSQL so tenant resolution and file rehydration
execute against the DB.
"""

from collections.abc import Generator
from datetime import datetime
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from core.workflow.file_reference import build_file_reference
from extensions.storage.storage_type import StorageType
from graphon.file import FILE_MODEL_IDENTITY, File, FileTransferMethod
from models.enums import CreatorUserRole
from models.model import App, AppMode, Conversation, Message, UploadFile


def _build_local_file_mapping(record_id: str, *, tenant_id: str | None = None) -> dict[str, object]:
    mapping: dict[str, object] = {
        "dify_model_identity": FILE_MODEL_IDENTITY,
        "transfer_method": FileTransferMethod.LOCAL_FILE,
        "reference": build_file_reference(record_id=record_id),
        "type": "document",
        "filename": "example.txt",
        "extension": ".txt",
        "mime_type": "text/plain",
        "size": 1,
    }
    if tenant_id is not None:
        mapping["tenant_id"] = tenant_id
    return mapping


class TestConversationMessageInputsTenantResolution:
    """Integration tests for Conversation/Message.inputs tenant resolution via real DB lookup."""

    @pytest.fixture(autouse=True)
    def _auto_rollback(self, db_session_with_containers: Session) -> Generator[None]:
        """Automatically rollback session changes after each test."""
        yield
        db_session_with_containers.rollback()

    def _create_app(self, db_session: Session) -> App:
        tenant_id = str(uuid4())
        app = App(
            tenant_id=tenant_id,
            name=f"App {uuid4()}",
            mode=AppMode.CHAT,
            enable_site=False,
            enable_api=True,
            is_demo=False,
            is_public=False,
            is_universal=False,
            created_by=str(uuid4()),
            updated_by=str(uuid4()),
        )
        db_session.add(app)
        db_session.flush()
        return app

    def _create_upload_file(self, db_session: Session, tenant_id: str, name: str = "example.txt") -> UploadFile:
        upload = UploadFile(
            tenant_id=tenant_id,
            storage_type=StorageType.LOCAL,
            key=f"uploads/{uuid4()}/{name}",
            name=name,
            size=1,
            extension="txt",
            mime_type="text/plain",
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=str(uuid4()),
            created_at=datetime.now(),
            used=True,
        )
        db_session.add(upload)
        db_session.flush()
        return upload

    @pytest.mark.parametrize("owner_cls", [Conversation, Message])
    def test_inputs_resolves_tenant_via_db_for_local_file(
        self,
        db_session_with_containers: Session,
        owner_cls: type,
    ) -> None:
        """Inputs resolves tenant_id from the real App row when file mapping has no tenant_id."""
        app = self._create_app(db_session_with_containers)
        upload = self._create_upload_file(db_session_with_containers, app.tenant_id)
        owner = owner_cls(app_id=app.id)
        owner.inputs = {"file": _build_local_file_mapping(upload.id)}

        restored_inputs = owner.inputs_with_session(session=db_session_with_containers)

        restored_file = restored_inputs["file"]
        assert isinstance(restored_file, File)
        assert restored_file.filename == "example.txt"
        assert restored_file.extension == ".txt"

    @pytest.mark.parametrize("owner_cls", [Conversation, Message])
    def test_inputs_uses_serialized_tenant_id_skipping_db_lookup(
        self,
        db_session_with_containers: Session,
        owner_cls: type,
    ) -> None:
        """Inputs uses tenant_id from the file mapping payload without requiring an App row."""
        payload_tenant_id = str(uuid4())
        upload = self._create_upload_file(db_session_with_containers, payload_tenant_id)
        owner = owner_cls(app_id=str(uuid4()))
        owner.inputs = {"file": _build_local_file_mapping(upload.id, tenant_id=payload_tenant_id)}

        restored_inputs = owner.inputs_with_session(session=db_session_with_containers)

        restored_file = restored_inputs["file"]
        assert isinstance(restored_file, File)
        assert restored_file.filename == "example.txt"

    @pytest.mark.parametrize("owner_cls", [Conversation, Message])
    def test_inputs_resolves_tenant_for_file_list(
        self,
        db_session_with_containers: Session,
        owner_cls: type,
    ) -> None:
        """Inputs resolves tenant_id for a list of file mappings."""
        app = self._create_app(db_session_with_containers)
        first_upload = self._create_upload_file(db_session_with_containers, app.tenant_id, "first.txt")
        second_upload = self._create_upload_file(db_session_with_containers, app.tenant_id, "second.txt")
        owner = owner_cls(app_id=app.id)
        owner.inputs = {
            "files": [
                _build_local_file_mapping(first_upload.id),
                _build_local_file_mapping(second_upload.id),
            ]
        }

        restored_inputs = owner.inputs_with_session(session=db_session_with_containers)

        restored_files = restored_inputs["files"]
        assert [file.filename for file in restored_files] == ["first.txt", "second.txt"]
        assert all(isinstance(file, File) for file in restored_files)
