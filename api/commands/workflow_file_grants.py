"""Manage legacy upload grants from the operator CLI."""

from itertools import batched
from typing import TextIO
from uuid import UUID, uuid4

import click
from flask.cli import AppGroup
from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from extensions.ext_database import db
from models.enums import CreatorUserRole, EndUserType
from models.model import (
    App,
    AppMode,
    DefaultEndUserSessionID,
    EndUser,
    UploadFile,
    WorkflowUploadGrant,
)

workflow_file_grants = AppGroup("workflow-file-grants")


@workflow_file_grants.command("import")
@click.option("--tenant", type=click.UUID, required=True)
@click.option("--source-app", type=click.UUID, required=True)
@click.option("--target-app", type=click.UUID, required=True)
@click.option("--user", help="Existing target Service API business user identifier.")
@click.option(
    "--all-app-users",
    is_flag=True,
    help="Explicitly authorize every Service API user of the target workflow.",
)
@click.option("--files", type=click.File("r"), required=True, help="One upload UUID per line.")
@click.option("--apply", is_flag=True, help="Commit the grants. Default is preview only.")
def import_grants(
    tenant: UUID,
    source_app: UUID,
    target_app: UUID,
    user: str | None,
    all_app_users: bool,
    files: TextIO,
    apply: bool,
):
    if bool(user) == all_app_users:
        raise click.UsageError("Specify exactly one of --user and --all-app-users.")
    ids: set[str] = set()
    for line_no, line in enumerate(files, 1):
        if line.strip():
            try:
                ids.add(str(UUID(line.strip())))
            except ValueError as exc:
                raise click.BadParameter(f"Invalid UUID on line {line_no}", param_hint="--files") from exc
    if not ids:
        raise click.BadParameter("Empty file list", param_hint="--files")
    batch = str(uuid4())
    tenant_id, source, target = map(str, (tenant, source_app, target_app))
    with Session(db.engine) as session, session.begin():
        if not session.scalar(
            select(App.id).where(
                App.id == target,
                App.tenant_id == tenant_id,
                App.mode == AppMode.WORKFLOW,
            )
        ):
            raise click.ClickException("Target workflow not found in tenant.")
        if not session.scalar(select(App.id).where(App.id == source, App.tenant_id == tenant_id)):
            raise click.ClickException("Source application not found in tenant.")
        end_users = select(EndUser.id).where(EndUser.tenant_id == tenant_id, EndUser.type == EndUserType.SERVICE_API)
        audience = "*"
        if user:
            matches = session.scalars(end_users.where(EndUser.app_id == target, EndUser.session_id == user)).all()
            if len(matches) != 1:
                raise click.ClickException("Expected exactly one existing target Service API user.")
            audience = matches[0]
        owners = end_users.where(
            EndUser.app_id == source,
            EndUser.session_id == DefaultEndUserSessionID.DEFAULT_SESSION_ID,
        )
        new = 0
        for chunk in batched(sorted(ids), 500):
            valid = set(
                session.scalars(
                    select(UploadFile.id).where(
                        UploadFile.tenant_id == tenant_id,
                        UploadFile.id.in_(chunk),
                        UploadFile.created_by_role == CreatorUserRole.END_USER,
                        UploadFile.created_by.in_(owners),
                    )
                )
            )
            if len(valid) != len(chunk):
                raise click.ClickException(
                    f"File missing or outside source scope: {min(set(chunk) - valid)}. No changes committed."
                )
            existing = set(
                session.scalars(
                    select(WorkflowUploadGrant.file_id).where(
                        WorkflowUploadGrant.tenant_id == tenant_id,
                        WorkflowUploadGrant.app_id == target,
                        WorkflowUploadGrant.audience == audience,
                        WorkflowUploadGrant.file_id.in_(chunk),
                    )
                )
            )
            pending = valid - existing
            if apply and pending:
                session.execute(
                    insert(WorkflowUploadGrant),
                    [
                        dict(
                            tenant_id=tenant_id,
                            app_id=target,
                            audience=audience,
                            file_id=file_id,
                            batch_id=batch,
                        )
                        for file_id in pending
                    ],
                )
            new += len(pending)
    click.echo(f"unique={len(ids)} new={new} existing={len(ids) - new} batch={batch if apply and new else '-'}")


@workflow_file_grants.command("revoke")
@click.option("--tenant", type=click.UUID, required=True)
@click.option("--batch", type=click.UUID, required=True)
def revoke_grants(tenant: UUID, batch: UUID):
    """Remove only grants created by this import batch."""
    with Session(db.engine) as session, session.begin():
        result = session.execute(
            delete(WorkflowUploadGrant.__table__).where(
                WorkflowUploadGrant.tenant_id == str(tenant),
                WorkflowUploadGrant.batch_id == str(batch),
            )
        )
    click.echo(f"revoked={result.rowcount}")
