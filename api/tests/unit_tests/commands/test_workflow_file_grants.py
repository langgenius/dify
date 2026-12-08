from types import SimpleNamespace
from uuid import uuid4

from flask import Flask
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from commands import workflow_file_grants as cli
from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom
from core.app.file_access.controller import DatabaseFileAccessController
from core.app.file_access.scope import FileAccessScope
from models.model import UploadFile, WorkflowUploadGrant


def test_batch_grant_lifecycle(tmp_path, monkeypatch):
    engine = create_engine("sqlite://")
    tenant, source, target, owner, reader, file_id = (str(uuid4()) for _ in range(6))
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE apps (id TEXT PRIMARY KEY, tenant_id TEXT, mode TEXT)")
        conn.exec_driver_sql(
            "CREATE TABLE end_users (id TEXT, tenant_id TEXT, app_id TEXT, type TEXT, session_id TEXT)"
        )
        conn.exec_driver_sql(
            "CREATE TABLE upload_files (id TEXT PRIMARY KEY, tenant_id TEXT, created_by_role TEXT, created_by TEXT)"
        )
        WorkflowUploadGrant.__table__.create(conn)
        for app in (source, target):
            conn.exec_driver_sql("INSERT INTO apps VALUES (?, ?, 'workflow')", (app, tenant))
        for app, uid, name in ((source, owner, "DEFAULT-USER"), (target, reader, "reader")):
            conn.exec_driver_sql("INSERT INTO end_users VALUES (?, ?, ?, 'service-api', ?)", (uid, tenant, app, name))
        conn.exec_driver_sql("INSERT INTO upload_files VALUES (?, ?, 'end_user', ?)", (file_id, tenant, owner))
    monkeypatch.setattr(cli, "db", SimpleNamespace(engine=engine))
    app = Flask(__name__)
    app.cli.add_command(cli.workflow_file_grants)
    runner = app.test_cli_runner()
    manifest = tmp_path / "ids"
    manifest.write_text(f"{file_id}\n{file_id}\n")
    args = [
        "workflow-file-grants",
        "import",
        "--tenant",
        tenant,
        "--source-app",
        source,
        "--target-app",
        target,
        "--files",
        str(manifest),
    ]

    def visible(app_id, uid, tid=tenant):
        scope = FileAccessScope(tid, uid, UserFrom.END_USER, InvokeFrom.SERVICE_API, workflow_app_id=app_id)
        stmt = DatabaseFileAccessController().apply_upload_file_filters(select(UploadFile), scope=scope)
        with Session(engine) as session:
            return session.scalar(stmt.with_only_columns(UploadFile.id).where(UploadFile.id == file_id)) == file_id

    def run(argv):
        result = runner.invoke(args=argv, catch_exceptions=False)
        assert result.exit_code == 0, result.output
        return result.output

    user_args = [*args, "--user", "reader"]
    assert "unique=1 new=1" in run(user_args)
    assert visible(source, owner) and not visible(target, reader)
    output = run([*user_args, "--apply"])
    batch = output.split("batch=")[1].strip()
    assert visible(target, reader) and visible(source, owner)
    assert not visible(source, reader) and not visible(target, str(uuid4()))
    assert not visible(target, reader, str(uuid4())) and not visible(None, reader)
    assert "new=0 existing=1" in run([*user_args, "--apply"])
    assert "revoked=1" in run(["workflow-file-grants", "revoke", "--tenant", tenant, "--batch", batch])
    assert not visible(target, reader) and visible(source, owner)
    manifest.write_text(f"{file_id}\n{uuid4()}\n")
    assert runner.invoke(args=[*args, "--all-app-users", "--apply"]).exit_code != 0
    assert not visible(target, reader)
    manifest.write_text(file_id)
    run([*args, "--all-app-users", "--apply"])
    assert visible(target, str(uuid4())) and not visible(source, reader)
    with Session(engine) as session:
        assert session.scalar(text("SELECT created_by FROM upload_files")) == owner
