import secrets
from collections import defaultdict

import click
from sqlalchemy import CursorResult, Row, func, select, update

from constants.languages import languages
from core.db.session_factory import session_factory
from extensions.ext_application_services import application_services
from libs.helper import email as email_validate
from libs.password import password_pattern, valid_password
from models.account import Account
from services.account.managed_service import ManagedAccountChanges
from services.account_email import normalize_email
from services.account_errors import AccountEmailAlreadyInUseError


@click.command("reset-password", help="Reset the account password.")
@click.option("--email", prompt=True, help="Account email to reset password for")
@click.option("--new-password", prompt=True, help="New password")
@click.option("--password-confirm", prompt=True, help="Confirm new password")
def reset_password(email, new_password, password_confirm):
    """
    Reset password of owner account
    Only available in SELF_HOSTED mode
    """
    if new_password.strip() != password_confirm.strip():
        click.echo(click.style("Passwords do not match.", fg="red"))
        return
    normalized_email = email.strip().lower()

    account = application_services().accounts.lifecycle.get_account_by_email_with_case_fallback(email.strip())

    if not account:
        click.echo(click.style(f"Account not found for email: {email}", fg="red"))
        return

    try:
        valid_password(new_password)
    except ValueError:
        click.echo(click.style(f"Invalid password. Must match {password_pattern}", fg="red"))
        return

    application_services().accounts.lifecycle.reset_password(account.id, new_password, email=normalized_email)
    click.echo(click.style("Password reset successfully.", fg="green"))


@click.command("reset-email", help="Reset the account email.")
@click.option("--email", prompt=True, help="Current account email")
@click.option("--new-email", prompt=True, help="New email")
@click.option("--email-confirm", prompt=True, help="Confirm new email")
def reset_email(email, new_email, email_confirm):
    """
    Replace account email
    :return:
    """
    if new_email.strip() != email_confirm.strip():
        click.echo(click.style("New emails do not match.", fg="red"))
        return
    normalized_new_email = new_email.strip().lower()

    account = application_services().accounts.lifecycle.get_account_by_email_with_case_fallback(email.strip())

    if not account:
        click.echo(click.style(f"Account not found for email: {email}", fg="red"))
        return

    try:
        email_validate(normalized_new_email)
    except ValueError:
        click.echo(click.style(f"Invalid email: {new_email}", fg="red"))
        return

    try:
        application_services().accounts.managed.apply_changes(
            account.id, ManagedAccountChanges(email=normalized_new_email)
        )
    except AccountEmailAlreadyInUseError:
        click.echo(click.style(f"Email already in use: {new_email}", fg="red"))
        return
    click.echo(click.style("Email updated successfully.", fg="green"))


@click.command("create-tenant", help="Create account and tenant.")
@click.option("--email", prompt=True, help="Tenant account email.")
@click.option("--name", prompt=True, help="Workspace name.")
@click.option("--language", prompt=True, help="Account language, default: en-US.")
def create_tenant(email: str, language: str | None = None, name: str | None = None):
    """
    Create tenant account
    """
    if not email:
        click.echo(click.style("Email is required.", fg="red"))
        return

    # Create account
    email = email.strip().lower()

    if "@" not in email:
        click.echo(click.style("Invalid email address.", fg="red"))
        return

    account_name = email.split("@")[0]

    if language not in languages:
        language = "en-US"

    # Validates name encoding for non-Latin characters.
    name = name.strip().encode("utf-8").decode("utf-8") if name else None

    # Generate a random password that satisfies the password policy.
    # The iteration limit guards against infinite loops caused by unexpected bugs in valid_password.
    for _ in range(100):
        new_password = secrets.token_urlsafe(16)
        try:
            valid_password(new_password)
            break
        except Exception:
            continue
    else:
        click.echo(click.style("Failed to generate a valid password. Please try again.", fg="red"))
        return

    # register account
    account = application_services().accounts.lifecycle.register(
        email=email,
        name=account_name,
        password=new_password,
        language=language,
        create_workspace_required=False,
    )
    application_services().workspaces.provisioning.create_owner_workspace(account.id, name=name, if_missing=True)

    click.echo(
        click.style(
            f"Account and tenant created.\nAccount: {email}\nPassword: {new_password}",
            fg="green",
        )
    )


@click.command(
    "backfill-account-normalized-email",
    help="Recompute normalized_email for every account. Default is a dry run; use --apply to write changes.",
)
@click.option("--batch-size", default=1000, show_default=True, type=click.IntRange(min=1), help="Accounts per batch.")
@click.option("--apply", is_flag=True, default=False, help="Write changes. Default is a dry run.")
def backfill_account_normalized_email(batch_size: int, apply: bool) -> None:
    scanned_count = 0
    changed_count = 0
    skipped_count = 0
    last_account_id: str | None = None

    while True:
        with session_factory.create_session() as session, session.begin():
            stmt = (
                select(Account.id, Account.email, Account.normalized_email).order_by(Account.id.asc()).limit(batch_size)
            )
            if last_account_id is not None:
                stmt = stmt.where(Account.id > last_account_id)
            rows = session.execute(stmt).all()
            if not rows:
                break

            for row in rows:
                normalized_email = normalize_email(row.email)
                if row.normalized_email == normalized_email:
                    continue
                if not apply:
                    changed_count += 1
                    continue
                # Matching the email read above leaves accounts whose email changed meanwhile untouched.
                result = session.execute(
                    update(Account)
                    .where(Account.id == row.id, Account.email == row.email)
                    .values(normalized_email=normalized_email, updated_at=Account.updated_at)
                )
                if not isinstance(result, CursorResult):
                    raise TypeError("normalized email update did not return a cursor result")
                if result.rowcount:
                    changed_count += 1
                else:
                    skipped_count += 1

        scanned_count += len(rows)
        last_account_id = rows[-1].id

    if apply:
        click.echo(
            click.style(
                f"Scanned {scanned_count} account(s). Updated {changed_count}. "
                f"Skipped {skipped_count} whose email changed during the backfill.",
                fg="green",
            )
        )
    else:
        click.echo(
            click.style(
                f"Dry run: scanned {scanned_count} account(s); {changed_count} would change. Use --apply to write.",
                fg="yellow",
            )
        )

    _report_duplicate_groups(dry_run=not apply)


def _report_duplicate_groups(*, dry_run: bool) -> None:
    """List accounts that share a stored normalized_email, grouped in the database."""
    duplicate_keys = (
        select(Account.normalized_email)
        .where(Account.normalized_email.is_not(None))
        .group_by(Account.normalized_email)
        .having(func.count() > 1)
    )
    with session_factory.create_session() as session:
        rows = session.execute(
            select(Account.normalized_email, Account.id, Account.email, Account.status)
            .where(Account.normalized_email.in_(duplicate_keys))
            .order_by(Account.normalized_email, Account.created_at, Account.id)
        ).all()

    # A case- or accent-insensitive collation can merge distinct values in GROUP BY, so group again by exact value.
    members_by_key: dict[str, list[Row]] = defaultdict(list)
    for row in rows:
        members_by_key[row.normalized_email].append(row)
    groups = [(key, members) for key, members in members_by_key.items() if len(members) > 1]
    click.echo(f"Found {len(groups)} duplicate normalized email group(s) in stored values.")
    if dry_run:
        click.echo("Rows that are still empty or outdated join their groups after --apply.")
    for normalized_email, members in groups:
        click.echo(click.style(f"Duplicate group {normalized_email}:", fg="yellow"))
        for member in members:
            click.echo(f"  id={member.id} email={member.email} status={member.status.value}")
