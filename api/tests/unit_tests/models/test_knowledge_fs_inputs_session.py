from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from core.workflow.file_reference import build_file_reference
from enums.creator import CreatorUserRole
from extensions.storage.storage_type import StorageType
from graphon.file import FILE_MODEL_IDENTITY, File, FileTransferMethod, FileType
from models.enums import MessageFileBelongsTo
from models.model import App, AppMode, Conversation, IconType, Message, MessageFile, UploadFile
from models.tools import ToolFile


def _build_local_file_mapping(record_id: str, *, tenant_id: str) -> dict[str, object]:
    return {
        "dify_model_identity": FILE_MODEL_IDENTITY,
        "tenant_id": tenant_id,
        "transfer_method": FileTransferMethod.LOCAL_FILE,
        "reference": build_file_reference(record_id=record_id),
        "type": "document",
        "filename": "example.txt",
        "extension": ".txt",
        "mime_type": "text/plain",
        "size": 1,
    }


def _create_app(session: Session) -> App:
    app = App(
        tenant_id=str(uuid4()),
        name=f"File owner {uuid4()}",
        description="",
        mode=AppMode.CHAT,
        icon_type=IconType.EMOJI,
        icon="file",
        icon_background="#FFFFFF",
        enable_site=False,
        enable_api=False,
        max_active_requests=0,
    )
    session.add(app)
    session.flush()
    return app


def _create_upload_file(session: Session, tenant_id: str, name: str) -> UploadFile:
    upload = UploadFile(
        tenant_id=tenant_id,
        storage_type=StorageType.LOCAL,
        key=f"uploads/{uuid4()}/{name}",
        name=name,
        size=12,
        extension=name.rsplit(".", maxsplit=1)[-1],
        mime_type="text/plain",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=str(uuid4()),
        created_at=datetime.now(UTC),
        used=True,
    )
    session.add(upload)
    session.flush()
    return upload


def test_inputs_with_session_rehydrates_files_without_global_factory(
    unbound_session_factory: sessionmaker[Session],
    sqlite_session_factory: sessionmaker[Session],
    sqlite_session: Session,
) -> None:
    assert unbound_session_factory is not sqlite_session_factory
    app = _create_app(sqlite_session)
    first_upload = _create_upload_file(sqlite_session, app.tenant_id, "first.txt")
    second_upload = _create_upload_file(sqlite_session, app.tenant_id, "second.txt")
    inputs = {
        "single": _build_local_file_mapping(first_upload.id, tenant_id=app.tenant_id),
        "list": [_build_local_file_mapping(second_upload.id, tenant_id=app.tenant_id)],
    }

    conversation = Conversation(app_id=app.id)
    conversation.inputs = inputs
    message = Message(app_id=app.id, conversation_id=str(uuid4()), query="", message=[], answer="")
    message.inputs = inputs

    conversation_inputs = conversation.inputs_with_session(session=sqlite_session)
    message_inputs = message.inputs_with_session(session=sqlite_session)

    conversation_single = conversation_inputs["single"]
    conversation_list = conversation_inputs["list"]
    message_single = message_inputs["single"]
    message_list = message_inputs["list"]
    assert isinstance(conversation_single, File)
    assert isinstance(message_single, File)
    assert isinstance(conversation_list, list)
    assert isinstance(message_list, list)
    assert [conversation_single.filename, message_single.filename] == ["first.txt", "first.txt"]
    assert [file.filename for file in conversation_list] == ["second.txt"]
    assert [file.filename for file in message_list] == ["second.txt"]


def test_message_files_with_session_uses_caller_session(
    unbound_session_factory: sessionmaker[Session],
    sqlite_session_factory: sessionmaker[Session],
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert unbound_session_factory is not sqlite_session_factory
    monkeypatch.setattr(dify_config, "FILES_URL", "https://files.example.com")
    app = _create_app(sqlite_session)
    upload = _create_upload_file(sqlite_session, app.tenant_id, "upload.txt")
    message_id = str(uuid4())
    tool_file = ToolFile(
        user_id=str(uuid4()),
        tenant_id=app.tenant_id,
        conversation_id=str(uuid4()),
        file_key="tools/report.txt",
        mimetype="text/plain",
        original_url="https://example.com/tools/report.txt",
        name="report.txt",
        size=12,
    )
    sqlite_session.add(tool_file)
    sqlite_session.flush()
    sqlite_session.add_all(
        [
            MessageFile(
                message_id=message_id,
                type=FileType.DOCUMENT,
                transfer_method=FileTransferMethod.LOCAL_FILE,
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by=str(uuid4()),
                belongs_to=MessageFileBelongsTo.USER,
                upload_file_id=upload.id,
            ),
            MessageFile(
                message_id=message_id,
                type=FileType.DOCUMENT,
                transfer_method=FileTransferMethod.REMOTE_URL,
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by=str(uuid4()),
                belongs_to=MessageFileBelongsTo.ASSISTANT,
                upload_file_id=upload.id,
                url="https://example.com/upload.txt",
            ),
            MessageFile(
                message_id=message_id,
                type=FileType.DOCUMENT,
                transfer_method=FileTransferMethod.TOOL_FILE,
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by=str(uuid4()),
                belongs_to=MessageFileBelongsTo.ASSISTANT,
                upload_file_id=tool_file.id,
                url=f"https://example.com/tools/{tool_file.id}.txt",
            ),
        ]
    )
    message = Message(app_id=app.id, conversation_id=str(uuid4()), query="", message=[], answer="")
    message.id = message_id
    sqlite_session.flush()

    files = message.message_files_with_session(session=sqlite_session)

    assert [info["filename"] for info in files] == ["upload.txt", "upload.txt", "report.txt"]
    assert [info["belongs_to"] for info in files] == [
        MessageFileBelongsTo.USER,
        MessageFileBelongsTo.ASSISTANT,
        MessageFileBelongsTo.ASSISTANT,
    ]
