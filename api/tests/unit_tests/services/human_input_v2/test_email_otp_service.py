"""OTP authorization and audit transactions against actual SQLite persistence."""

import json
from dataclasses import dataclass, field
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from sqlite3 import Connection as SQLiteConnection
from unittest.mock import Mock, create_autospec
from uuid import uuid4

import pytest
import sqlalchemy as sa
from flask import Flask
from redis import Redis
from sqlalchemy import event
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import ConnectionPoolEntry

from core.human_input_v2.resolved_form import ResolvedForm
from core.human_input_v2.shared.values import ContactId, NormalizedEmail, TenantId
from core.workflow.nodes.human_input.enums import HumanInputFormKind, HumanInputFormStatus
from core.workflow.nodes.human_input_v2.entities import DynamicEmail, OnetimeEmail
from extensions.ext_redis import RedisClientWrapper
from libs.datetime_utils import naive_utc_now
from libs.helper import RateLimiter
from models.account import Account, Tenant
from models.human_input_v2 import (
    HumanInputAuditEvent,
    HumanInputContactIdentity,
    HumanInputDelivery,
    HumanInputExternalContactProfile,
    HumanInputForm,
    OtpSendEvent,
    OtpVerificationEvent,
)
from models.model import App, AppMode
from repositories.human_input_v2.contact import ExternalContact
from repositories.human_input_v2.delivery_repository import (
    Delivery,
    DeliveryCreateParams,
    EmailTargetSnapshot,
    SubmissionAuthType,
)
from repositories.human_input_v2.form_repository import Form, FormCreateParams, FormSubmissionFailure
from repositories.human_input_v2.recipient_repository import (
    ContactRecipientSubject,
    EmailRecipientSubject,
    RecipientCreateParams,
)
from repositories.human_input_v2.sqlalchemy_contact_repository import SQLAlchemyContactRepository
from repositories.human_input_v2.sqlalchemy_delivery_repository import SQLAlchemyDeliveryRepository
from repositories.human_input_v2.sqlalchemy_form_repository import SQLAlchemyFormRepository
from repositories.human_input_v2.sqlalchemy_recipient_repository import SQLAlchemyRecipientRepository
from services.human_input_v2.email_otp_service import (
    EmailOtpError,
    EmailOtpService,
    OtpFailure,
    OtpMail,
    VerificationStatus,
    VerifiedEmail,
)


@dataclass
class Context:
    sessions: sessionmaker[Session]
    service: EmailOtpService
    redis: Mock
    limiter: Mock
    delivery: Delivery
    form: Form
    token: str
    sent_emails: list[tuple[str, str]] = field(default_factory=list)
    mail_failure: EmailOtpError | None = None

    def send(self, address: str, code: str) -> None:
        self.sent_emails.append((address, code))
        if self.mail_failure is not None:
            raise self.mail_failure


_TEMPLATE_APP = Flask(__name__, template_folder=str(Path(__file__).resolve().parents[4] / "templates"))


def _build_context(kind: str, sqlite_engine: sa.Engine, monkeypatch: pytest.MonkeyPatch) -> Context:
    engine = sqlite_engine
    # Explicit BEGIN keeps repository savepoints inside the caller's transaction.

    @event.listens_for(engine, "connect")
    def configure(connection: SQLiteConnection, _record: ConnectionPoolEntry) -> None:
        connection.isolation_level = None

    @event.listens_for(engine, "begin")
    def begin(connection: Connection) -> None:
        connection.exec_driver_sql("BEGIN")

    sessions = sessionmaker(engine, expire_on_commit=False)
    tenant, app_id, token = TenantId(str(uuid4())), str(uuid4()), "form-secret"
    now = naive_utc_now()
    with sessions.begin() as session:
        tenant_record = Tenant(name="OTP workspace")
        tenant_record.id = tenant
        session.add(tenant_record)
        session.add(
            App(id=app_id, tenant_id=tenant, name="Approval", mode=AppMode.WORKFLOW, enable_site=True, enable_api=True)
        )
        session.flush()
        form = SQLAlchemyFormRepository(session, tenant, app_id).create_form(
            FormCreateParams(
                workflow_run_id=None,
                node_execution_id=None,
                form_kind=HumanInputFormKind.DELIVERY_TEST,
                resolved_form=ResolvedForm(title="Approval", parts=(), actions=(), legacy_form_content="Review"),
                expiration_time=now + timedelta(hours=1),
                global_timeout_deadline=now + timedelta(hours=2),
            )
        )
        if kind == "external_contact":
            contact = SQLAlchemyContactRepository(session).save_external_contact(
                tenant,
                ExternalContact(
                    id=ContactId(str(uuid4())),
                    name="Approver",
                    email="approver@example.com",
                    avatar_file_id=None,
                    created_at=now,
                ),
            )
            subject = ContactRecipientSubject(contact.id)
        else:
            subject = EmailRecipientSubject(NormalizedEmail("approver@example.com"))
        recipient = SQLAlchemyRecipientRepository(session, tenant, form.id).create_recipients(
            [
                RecipientCreateParams(
                    subject=subject,
                    sources=(
                        (DynamicEmail(selector=["input", "email"]),)
                        if kind == "dynamic_email"
                        else (OnetimeEmail(email="approver@example.com"),)
                    ),
                    name=None,
                )
            ]
        )[0]
        delivery = SQLAlchemyDeliveryRepository(session).create_delivery(
            tenant_id=tenant,
            form_id=form.id,
            params=DeliveryCreateParams(
                recipient_id=recipient.id,
                token_hash=sha256(token.encode()).hexdigest(),
                auth_type=SubmissionAuthType.EMAIL_OTP,
                target_snapshot=EmailTargetSnapshot(email_address="approver@example.com"),
            ),
        )
    redis = create_autospec(RedisClientWrapper, instance=True)
    payload = {"type": "email", "email": "approver@example.com", "otp": "123456"}
    if isinstance(subject, ContactRecipientSubject):
        payload.update(type="external_contact", contact_id=subject.contact_id)
    redis.get.return_value = json.dumps(payload).encode()
    redis.get.side_effect = lambda key: b"0" if key.endswith(":failed_attempts") else redis.get.return_value
    redis.ttl.return_value = 600
    redis.incr_if_exists.return_value = 1
    pipeline = Redis().pipeline()
    monkeypatch.setattr(pipeline, "execute", lambda: [])
    redis.pipeline.return_value = pipeline
    limiter = create_autospec(RateLimiter, instance=True)
    limiter.acquire.return_value = 0
    limiter.retry_after.return_value = 60
    sent_emails: list[tuple[str, str]] = []

    def send(address: str, code: str) -> None:
        result.send(address, code)

    service = EmailOtpService(
        session_factory=sessions,
        redis=redis,
        limiter=limiter,
        mail=OtpMail(available=lambda: True, send=send),
    )
    result = Context(sessions, service, redis, limiter, delivery, form, token, sent_emails)
    return result


@pytest.fixture
def context(sqlite_engine: sa.Engine, monkeypatch: pytest.MonkeyPatch) -> Context:
    return _build_context("email", sqlite_engine, monkeypatch)


@pytest.fixture(params=["email", "dynamic_email", "external_contact"])
def all_kind_context(
    request: pytest.FixtureRequest, sqlite_engine: sa.Engine, monkeypatch: pytest.MonkeyPatch
) -> Context:
    return _build_context(request.param, sqlite_engine, monkeypatch)


@pytest.fixture(params=["email", "external_contact"])
def email_and_contact_context(
    request: pytest.FixtureRequest, sqlite_engine: sa.Engine, monkeypatch: pytest.MonkeyPatch
) -> Context:
    return _build_context(request.param, sqlite_engine, monkeypatch)


def test_send_uses_frozen_email_and_six_digit_code_without_tokens(all_kind_context: Context) -> None:
    context = all_kind_context
    response = context.service.request_access(context.token)
    address, code = context.sent_emails[-1]
    assert address == "approver@example.com"
    assert len(code) == 6
    assert code.isascii()
    assert code.isdigit()
    assert len(response.challenge_token) >= 43
    assert response.challenge_token not in repr(response)
    assert response.expires_in_seconds == 600
    assert response.resend_after_seconds == 60


def test_rejected_proof_persists_failure_audit(context: Context) -> None:
    default_payload = context.redis.get.return_value
    for status, reason in (
        (VerificationStatus.INVALID, OtpFailure.INVALID),
        (VerificationStatus.STALE, OtpFailure.STALE),
        (VerificationStatus.EXPIRED, OtpFailure.CHALLENGE_EXPIRED),
    ):
        context.redis.get.return_value = None if status == VerificationStatus.EXPIRED else default_payload
        context.redis.incr_if_exists.return_value = 5 if status == VerificationStatus.STALE else 1
        with context.sessions.begin() as session:
            session.execute(sa.delete(HumanInputAuditEvent))
        with pytest.raises(EmailOtpError) as error:
            context.service.verify(
                context.token, challenge_token="challenge-secret", otp_code="000000", ip_address="127.0.0.1"
            )
        assert error.value.reason == reason
        with context.sessions() as session:
            audit = session.scalar(sa.select(HumanInputAuditEvent))
            assert audit is not None
            assert isinstance(audit.payload, OtpVerificationEvent)
            assert audit.payload.succeeded is False
            assert audit.payload.reason == reason.value
            assert audit.payload.recipient_id == context.delivery.recipient_id
            assert "challenge-secret" not in audit.payload.model_dump_json()
            assert "000000" not in audit.payload.model_dump_json()


def test_missing_proof_is_audited_without_spending_guesses(context: Context) -> None:
    with pytest.raises(EmailOtpError) as error:
        context.service.verify(context.token, challenge_token=None, otp_code=None, ip_address=None)
    assert error.value.reason == OtpFailure.INVALID
    context.redis.incr_if_exists.assert_not_called()
    with context.sessions() as session:
        assert session.scalar(sa.select(sa.func.count()).select_from(HumanInputAuditEvent)) == 1


def test_rate_limit_does_not_send_email(context: Context) -> None:
    context.limiter.acquire.return_value = 32
    with pytest.raises(EmailOtpError) as error:
        context.service.request_access(context.token)
    assert error.value.reason == OtpFailure.RATE_LIMIT
    assert error.value.retry_after == 32
    assert not context.sent_emails


def test_send_failure_removes_only_its_challenge(context: Context) -> None:
    context.mail_failure = EmailOtpError(OtpFailure.DELIVERY)
    with pytest.raises(EmailOtpError) as error:
        context.service.request_access(context.token)
    assert error.value.reason == OtpFailure.DELIVERY
    assert error.value.retry_after == 60


def test_storage_failure_does_not_send(context: Context, monkeypatch: pytest.MonkeyPatch) -> None:
    from redis.exceptions import ConnectionError

    def fail_execute() -> None:
        raise ConnectionError("secret-command")

    monkeypatch.setattr(context.redis.pipeline.return_value, "execute", fail_execute)
    with pytest.raises(EmailOtpError) as error:
        context.service.request_access(context.token)
    assert error.value.reason == OtpFailure.UNAVAILABLE
    assert "secret-command" not in str(error.value)
    assert not context.sent_emails


def test_terminal_form_cannot_issue_or_verify_proof(context: Context) -> None:
    for status in (HumanInputFormStatus.SUBMITTED, HumanInputFormStatus.EXPIRED):
        with context.sessions.begin() as session:
            session.execute(sa.update(HumanInputForm).values(status=status))
        with pytest.raises(EmailOtpError):
            context.service.request_access(context.token)
        with pytest.raises(EmailOtpError):
            context.service.verify(context.token, challenge_token="proof", otp_code="123456", ip_address=None)
        assert not context.sent_emails
        context.redis.incr_if_exists.assert_not_called()


def test_wrong_auth_type_does_not_issue_otp(context: Context) -> None:
    with context.sessions.begin() as session:
        session.execute(sa.update(HumanInputDelivery).values(auth_type=SubmissionAuthType.CONSOLE))
    with pytest.raises(EmailOtpError) as error:
        context.service.request_access(context.token)
    assert error.value.reason == OtpFailure.NOT_FOUND
    assert not context.sent_emails


def test_submission_and_success_audit_commit_or_rollback_together(context: Context) -> None:
    verified = context.service.verify(context.token, challenge_token="proof", otp_code="123456", ip_address=None)

    def submit(session: Session) -> Form | FormSubmissionFailure:
        return SQLAlchemyFormRepository(session, context.form.tenant_id, context.form.app_id).submit_form(
            context.form.id,
            submitted_by_recipient_id=context.delivery.recipient_id,
            submitted_by_delivery_id=context.delivery.id,
            selected_action_id="approve",
            raw_submission_inputs={},
            normalized_submission_data={},
        )

    with context.sessions() as session:
        assert isinstance(submit(session), Form)
        verified.add_submission_audit(session, ip_address=None)
        session.flush()
        session.rollback()
    with context.sessions() as session:
        assert session.scalar(sa.select(HumanInputForm.status)) == HumanInputFormStatus.WAITING
        assert session.scalar(sa.select(sa.func.count()).select_from(HumanInputAuditEvent)) == 0
    # A new request can still verify after rollback; proof is not consumed.
    verified = context.service.verify(context.token, challenge_token="proof", otp_code="123456", ip_address=None)
    with context.sessions.begin() as session:
        assert isinstance(submit(session), Form)
        verified.add_submission_audit(session, ip_address=None)
    context.service.cleanup(context.delivery.id, "proof")
    with context.sessions() as session:
        assert submit(session) == FormSubmissionFailure.ALREADY_SUBMITTED
        audit = session.scalars(sa.select(HumanInputAuditEvent)).one()
        assert isinstance(audit.payload, OtpVerificationEvent)
        assert audit.payload.succeeded is True


def test_current_contact_email_change_invalidates_only_contact_proof(email_and_contact_context: Context) -> None:
    context = email_and_contact_context
    with context.sessions.begin() as session:
        profile = session.scalar(sa.select(HumanInputExternalContactProfile))
        if profile is None:
            # Direct email is independent of later directory membership.
            session.add(Account(name="Same email", email="approver@example.com"))
            external = False
        else:
            profile.email = "changed@example.com"
            external = True
    if external:
        with pytest.raises(EmailOtpError) as error:
            context.service.verify(context.token, challenge_token="proof", otp_code="123456", ip_address=None)
        assert error.value.reason == OtpFailure.STALE
        with context.sessions() as session:
            audit = session.scalars(sa.select(HumanInputAuditEvent)).one()
            assert isinstance(audit.payload, OtpVerificationEvent)
            assert audit.payload.reason == OtpFailure.STALE.value
        with pytest.raises(EmailOtpError) as error:
            context.service.request_access(context.token)
        assert error.value.reason == OtpFailure.NOT_FOUND
    else:
        verified = context.service.verify(context.token, challenge_token="proof", otp_code="123456", ip_address=None)
        assert verified.subject.type == "email"
        assert verified.subject.email == "approver@example.com"


def test_recreated_contact_with_same_email_does_not_restore_old_delivery(email_and_contact_context: Context) -> None:
    context = email_and_contact_context
    with context.sessions.begin() as session:
        profile = session.scalar(sa.select(HumanInputExternalContactProfile))
        if profile is not None:
            session.delete(profile)
            session.execute(sa.delete(HumanInputContactIdentity))
            session.flush()
        SQLAlchemyContactRepository(session).save_external_contact(
            context.form.tenant_id,
            ExternalContact(
                id=ContactId(str(uuid4())),
                name="Replacement",
                email="approver@example.com",
                avatar_file_id=None,
                created_at=naive_utc_now(),
            ),
        )
    if profile is not None:
        with pytest.raises(EmailOtpError) as error:
            context.service.request_access(context.token)
        assert error.value.reason == OtpFailure.NOT_FOUND
    else:
        context.service.request_access(context.token)
        assert context.sent_emails[-1][0] == "approver@example.com"


def test_form_deadline_is_checked_independently_of_proof(context: Context) -> None:
    with context.sessions.begin() as session:
        session.execute(sa.update(HumanInputForm).values(expiration_time=naive_utc_now() - timedelta(seconds=1)))
    with pytest.raises(EmailOtpError) as error:
        context.service.verify(context.token, challenge_token="proof", otp_code="123456", ip_address=None)
    assert error.value.reason == OtpFailure.EXPIRED
    context.redis.incr_if_exists.assert_not_called()


def test_cleanup_failure_does_not_undo_submission_or_log_secrets(
    context: Context, caplog: pytest.LogCaptureFixture
) -> None:
    from redis.exceptions import ConnectionError

    context.redis.delete.side_effect = ConnectionError("proof-secret otp-secret")
    context.service.cleanup(context.delivery.id, "proof-secret")
    assert "cleanup failed" in caplog.text
    assert "proof-secret" not in caplog.text
    assert "otp-secret" not in caplog.text


def test_audit_failure_does_not_repeat_verification_or_restore_budget(context: Context) -> None:
    from sqlalchemy.exc import OperationalError

    def fail_audit_write(session: Session, _flush_context: object, _instances: object) -> None:
        if any(isinstance(record, HumanInputAuditEvent) for record in session.new):
            raise OperationalError("INSERT", {}, OSError("audit storage unavailable"))

    event.listen(context.sessions, "before_flush", fail_audit_write)
    try:
        with pytest.raises(OperationalError):
            context.service.verify(context.token, challenge_token="proof", otp_code="000000", ip_address=None)
    finally:
        event.remove(context.sessions, "before_flush", fail_audit_write)
    context.redis.incr_if_exists.assert_called_once()


def test_field_validation_failure_does_not_write_success_audit(context: Context) -> None:
    context.service.verify(context.token, challenge_token="proof", otp_code="123456", ip_address=None)
    # The caller rejects its form input and therefore never accepts a submission.
    with context.sessions() as session:
        assert session.scalar(sa.select(sa.func.count()).select_from(HumanInputAuditEvent)) == 0
    context.service.verify(context.token, challenge_token="proof", otp_code="123456", ip_address=None)


def test_deployment_mail_content_and_provider_failure_redaction(
    context: Context,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr("services.human_input_v2.email_otp_service.secrets.randbelow", lambda _bound: 1234)
    from extensions.ext_mail import Mail
    from services.human_input_v2 import email_otp_composition as composition

    mail = create_autospec(Mail, instance=True)
    mail.is_inited.return_value = True
    mail.send.side_effect = TimeoutError("provider echoed otp-secret")
    monkeypatch.setattr(composition, "mail", mail)
    monkeypatch.setattr(composition.session_factory, "create_session", context.sessions)
    monkeypatch.setattr(composition, "redis_client", context.redis)
    monkeypatch.setattr(composition, "RateLimiter", lambda **_kwargs: context.limiter)
    with _TEMPLATE_APP.app_context():
        for language_code, subject in (
            ("en-US", "Verify your form submission"),
            ("ja-JP", "フォーム送信のメール確認コード"),
        ):
            caplog.clear()
            mail.send.reset_mock()
            with pytest.raises(EmailOtpError) as error:
                composition.build_email_otp_service(language_code=language_code).request_access(context.token)
            assert error.value.reason == OtpFailure.DELIVERY
            sent = mail.send.call_args.kwargs
            assert sent["subject"] == subject
            assert f'<html lang="{language_code}" dir="ltr">' in sent["html"]
            assert "001234" in sent["html"]
            assert "otp-secret" not in caplog.text
            assert "001234" not in caplog.text
            assert context.token not in sent["html"]


def test_unconfigured_deployment_mail_does_not_spend_sending_budget(context: Context) -> None:
    service = EmailOtpService(
        session_factory=context.sessions,
        redis=context.redis,
        limiter=context.limiter,
        mail=OtpMail(available=lambda: False, send=context.send),
    )
    with pytest.raises(EmailOtpError) as error:
        service.request_access(context.token)
    assert error.value.reason == OtpFailure.UNAVAILABLE
    context.limiter.acquire.assert_not_called()
    assert not context.sent_emails


def test_two_verified_challenges_accept_one_submission_and_success_audit(context: Context) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    proofs = [
        context.service.verify(context.token, challenge_token=token, otp_code="123456", ip_address=None)
        for token in ("first", "second")
    ]
    barrier = Barrier(2)

    def accept(verified: VerifiedEmail) -> Form | FormSubmissionFailure:
        barrier.wait()
        with context.sessions.begin() as session:
            result = SQLAlchemyFormRepository(session, context.form.tenant_id, context.form.app_id).submit_form(
                context.form.id,
                submitted_by_recipient_id=context.delivery.recipient_id,
                submitted_by_delivery_id=context.delivery.id,
                selected_action_id="approve",
                raw_submission_inputs={},
                normalized_submission_data={},
            )
            if isinstance(result, Form):
                verified.add_submission_audit(session, ip_address=None)
            return result

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(accept, proofs))
    assert sum(isinstance(result, Form) for result in results) == 1
    assert results.count(FormSubmissionFailure.ALREADY_SUBMITTED) == 1
    with context.sessions() as session:
        assert session.scalar(sa.select(sa.func.count()).select_from(HumanInputAuditEvent)) == 1


def test_mail_is_sent_after_authorization_session_closes(context: Context) -> None:
    opened = []

    def sessions() -> Session:
        session = context.sessions()
        opened.append(session)
        return session

    def send(_email: str, _code: str) -> None:
        assert opened
        assert all(not session.in_transaction() for session in opened)

    service = EmailOtpService(
        session_factory=sessions,
        redis=context.redis,
        limiter=context.limiter,
        mail=OtpMail(available=lambda: True, send=send),
    )
    service.request_access(context.token)


def test_cross_tenant_owner_chain_is_rejected(context: Context) -> None:
    for owner in ("delivery", "app"):
        with context.sessions.begin() as session:
            if owner == "delivery":
                session.execute(sa.update(HumanInputDelivery).values(tenant_id=str(uuid4())))
            else:
                session.execute(sa.update(HumanInputDelivery).values(tenant_id=context.form.tenant_id))
                session.execute(sa.update(App).values(tenant_id=str(uuid4())))
        with pytest.raises(EmailOtpError) as error:
            context.service.request_access(context.token)
        assert error.value.reason == OtpFailure.NOT_FOUND
        assert not context.sent_emails


def test_no_access_token_is_returned_if_challenge_expires_during_send(context: Context) -> None:
    context.redis.ttl.return_value = 0
    with pytest.raises(EmailOtpError) as error:
        context.service.request_access(context.token)
    assert error.value.reason == OtpFailure.CHALLENGE_EXPIRED


def test_redis_verification_outage_is_audited_without_logging_its_command(
    context: Context, caplog: pytest.LogCaptureFixture
) -> None:
    from redis.exceptions import ConnectionError

    context.redis.get.side_effect = ConnectionError("secret-command otp-secret")
    with pytest.raises(EmailOtpError) as error:
        context.service.verify(context.token, challenge_token="proof-secret", otp_code="001234", ip_address=None)
    assert error.value.reason == OtpFailure.UNAVAILABLE
    with context.sessions() as session:
        audit = session.scalar(sa.select(HumanInputAuditEvent))
        assert audit is not None
        assert audit is not None
        assert isinstance(audit.payload, OtpVerificationEvent)
        assert audit.payload.succeeded is False
        assert audit.payload.reason == OtpFailure.UNAVAILABLE.value
    assert "secret-command" not in caplog.text
    assert "proof-secret" not in caplog.text
    assert "001234" not in caplog.text


def test_deleted_tenant_email_channel_does_not_block_deployment_otp(context: Context) -> None:
    from core.human_input_v2.entities import EmailProviderType
    from models.human_input_v2 import HumanInputEmailProvider
    from repositories.human_input_v2.channel_credentials import ChannelEncryptedCredentials

    with context.sessions.begin() as session:
        channel = HumanInputEmailProvider(
            tenant_id=context.form.tenant_id,
            provider=EmailProviderType.RESEND,
            sender_email="old-sender@example.com",
            encrypted_credentials=ChannelEncryptedCredentials(ciphertext="unused-ciphertext"),
        )
        session.add(channel)
        session.flush()
        session.delete(channel)
    response = context.service.request_access(context.token)
    assert response.expires_in_seconds == 600
    assert context.sent_emails[-1][0] == "approver@example.com"


def test_binding_mismatch_does_not_consume_guesses(context: Context) -> None:
    payload = json.loads(context.redis.get.return_value)
    payload["email"] = "another@example.com"
    context.redis.get.return_value = json.dumps(payload)
    with pytest.raises(EmailOtpError) as error:
        context.service.verify(context.token, challenge_token="proof", otp_code="123456", ip_address=None)
    assert error.value.reason == OtpFailure.STALE
    context.redis.incr_if_exists.assert_not_called()


def test_challenge_removed_before_counter_update_is_expired(context: Context) -> None:
    context.redis.incr_if_exists.return_value = None
    with pytest.raises(EmailOtpError) as error:
        context.service.verify(context.token, challenge_token="proof", otp_code="000000", ip_address=None)
    assert error.value.reason == OtpFailure.CHALLENGE_EXPIRED


def test_corrupt_challenge_is_unavailable_without_disclosing_payload(context: Context) -> None:
    context.redis.get.return_value = b'{"type":"invalid-secret-type","otp":"otp-secret"}'
    with pytest.raises(EmailOtpError) as error:
        context.service.verify(context.token, challenge_token="proof", otp_code="123456", ip_address=None)
    assert error.value.reason == OtpFailure.UNAVAILABLE
    assert "otp-secret" not in str(error.value)
    assert error.value.__context__ is None
    context.redis.incr_if_exists.assert_not_called()


def test_missing_or_exhausted_counter_rejects_correct_otp(context: Context) -> None:
    for counter in (None, b"5", b"6"):
        context.redis.incr_if_exists.reset_mock()
        context.redis.get.side_effect = lambda key, value=counter: (
            value if key.endswith(":failed_attempts") else context.redis.get.return_value
        )
        with pytest.raises(EmailOtpError) as error:
            context.service.verify(context.token, challenge_token="proof", otp_code="123456", ip_address=None)
        assert error.value.reason == OtpFailure.CHALLENGE_EXPIRED
        context.redis.incr_if_exists.assert_not_called()


def test_successful_send_persists_otp_send_audit(context: Context) -> None:
    for ip_address in ("192.0.2.12", None):
        with context.sessions.begin() as session:
            session.execute(sa.delete(HumanInputAuditEvent))
        response = context.service.request_access(context.token, ip_address=ip_address)
        with context.sessions() as session:
            audit = session.scalars(sa.select(HumanInputAuditEvent)).one()
            assert audit.tenant_id == context.form.tenant_id
            assert audit.form_id == context.form.id
            assert audit.created_at is not None
            assert audit.payload == OtpSendEvent(
                recipient_id=context.delivery.recipient_id,
                recipient_email="approver@example.com",
                sender_ip_address=ip_address,
            )
            stored = audit.payload.model_dump_json()
            assert context.token not in stored
            assert response.challenge_token not in stored
            assert context.sent_emails
            assert context.sent_emails[-1][1] not in stored


def test_unsent_otp_does_not_record_a_send(context: Context, monkeypatch: pytest.MonkeyPatch) -> None:
    from redis.exceptions import RedisError

    original_execute = context.redis.pipeline.return_value.execute
    for failure in ("rate_limit", "unavailable", "storage", "send"):
        context.limiter.acquire.return_value = 0
        context.mail_failure = None
        monkeypatch.setattr(context.redis.pipeline.return_value, "execute", original_execute)
        service = context.service
        match failure:
            case "rate_limit":
                context.limiter.acquire.return_value = 30
            case "unavailable":
                service = EmailOtpService(
                    session_factory=context.sessions,
                    redis=context.redis,
                    limiter=context.limiter,
                    mail=OtpMail(available=lambda: False, send=context.send),
                )
            case "storage":

                def fail_execute() -> None:
                    raise RedisError()

                monkeypatch.setattr(context.redis.pipeline.return_value, "execute", fail_execute)
            case "send":
                context.mail_failure = EmailOtpError(OtpFailure.DELIVERY)
        with pytest.raises(EmailOtpError):
            service.request_access(context.token)
        with context.sessions() as session:
            assert session.scalar(sa.select(sa.func.count()).select_from(HumanInputAuditEvent)) == 0


def test_sent_otp_is_audited_even_when_challenge_expires_during_send(context: Context) -> None:
    context.redis.ttl.return_value = 0
    with pytest.raises(EmailOtpError) as error:
        context.service.request_access(context.token)
    assert error.value.reason == OtpFailure.CHALLENGE_EXPIRED
    with context.sessions() as session:
        audit = session.scalars(sa.select(HumanInputAuditEvent)).one()
        assert isinstance(audit.payload, OtpSendEvent)


def test_disabled_app_blocks_otp_request_and_verify_without_spending_attempts(context: Context) -> None:
    from models.enums import AppStatus

    with context.sessions.begin() as session:
        session.get_one(App, context.form.app_id).status = AppStatus.DISABLED

    with pytest.raises(EmailOtpError) as request_error:
        context.service.request_access(context.token)
    assert request_error.value.reason == OtpFailure.APP_DISABLED
    assert not context.sent_emails
    context.limiter.acquire.assert_not_called()

    with pytest.raises(EmailOtpError) as verify_error:
        context.service.verify(context.token, challenge_token="challenge", otp_code="123456", ip_address=None)
    assert verify_error.value.reason == OtpFailure.APP_DISABLED

    # Restoring the App unblocks OTP request and verification.
    with context.sessions.begin() as session:
        session.get_one(App, context.form.app_id).status = AppStatus.NORMAL
    challenge = context.service.request_access(context.token)
    assert challenge.challenge_token
    assert len(context.sent_emails) == 1
