"""Infrastructure adapters for account email registration."""

import secrets
import uuid
from typing import override

from configs import dify_config
from extensions.ext_redis import RedisClientWrapper
from libs.helper import RateLimiter, TokenManager
from services.account.email_registration_service import (
    AccountRegistrationGateway,
    AccountRegistrationPolicyGateway,
    EmailRegistrationCodeGenerator,
    EmailRegistrationNotificationGateway,
    EmailRegistrationSecurityGateway,
    EmailRegistrationSendLimiter,
    EmailRegistrationTokenClaim,
    EmailRegistrationTokenGateway,
)
from services.account.login_service import ConsoleAuthSecurityGateway
from services.account.service import AccountService
from services.account_errors import (
    AccountEmailDomainSuspendedError,
    AccountEmailFrozenError,
    AccountNormalizedEmailAlreadyInUseError,
    AccountRegisterError,
    EmailRegistrationSeatsLimitError,
    EmailRegistrationWorkspaceLimitError,
    SeatsLimitExceededError,
)
from services.account_security_gateway import RedisAccountEmailSecurityGateway
from services.billing_service import BillingService
from services.entities.account_entities import (
    AccountEmailRegistrationPhase,
    AccountEmailRegistrationToken,
    AccountSessionTokens,
)
from services.errors.workspace import WorkspacesLimitExceededError
from tasks.mail_register_task import send_email_register_mail_task, send_email_register_mail_task_when_account_exist

_RELEASE_EMAIL_REGISTRATION_LUA = """
if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end
return redis.call('DEL', KEYS[1])
"""


class TokenManagerEmailRegistrationTokenGateway(EmailRegistrationTokenGateway):
    def __init__(self, *, redis: RedisClientWrapper) -> None:
        self._redis = redis

    @override
    def get(self, token: str) -> AccountEmailRegistrationToken | None:
        payload = TokenManager.get_token_data(token, "email_register")
        if payload is None:
            return None
        email = payload.get("email")
        code = payload.get("code")
        phase_value = payload.get("phase")
        if not isinstance(email, str) or not isinstance(code, str):
            return None
        if phase_value is None:
            phase = None
        else:
            try:
                phase = AccountEmailRegistrationPhase(phase_value)
            except (TypeError, ValueError):
                return None
        return AccountEmailRegistrationToken(email=email, code=code, phase=phase)

    @override
    def issue(self, token_data: AccountEmailRegistrationToken) -> str:
        additional_data = {"code": token_data.code}
        if token_data.phase is not None:
            additional_data["phase"] = token_data.phase.value
        return TokenManager.generate_token(
            email=token_data.email,
            token_type="email_register",
            additional_data=additional_data,
        )

    @override
    def revoke(self, token: str) -> None:
        TokenManager.revoke_token(token, "email_register")

    @override
    def claim(self, token: str) -> EmailRegistrationTokenClaim | None:
        ttl = self._redis.pttl(self._token_key(token))
        if ttl <= 0:
            return None
        claim_id = str(uuid.uuid4())
        claimed = self._redis.set(
            self._claim_key(token),
            claim_id,
            nx=True,
            px=ttl,
        )
        if not claimed:
            return None
        try:
            token_data = self.get(token)
        except BaseException:
            self.release(token, claim_id)
            raise
        if token_data is None:
            self.release(token, claim_id)
            return None
        return EmailRegistrationTokenClaim(token_data=token_data, claim_id=claim_id)

    @override
    def consume(self, token: str, claim_id: str) -> None:
        self._ensure_claim_owner(token, claim_id)
        self._redis.delete(self._token_key(token))
        self.release(token, claim_id)

    @override
    def release(self, token: str, claim_id: str) -> None:
        self._redis.register_script(_RELEASE_EMAIL_REGISTRATION_LUA)(
            keys=[self._claim_key(token)],
            args=[claim_id],
        )

    def _ensure_claim_owner(self, token: str, claim_id: str) -> None:
        stored_claim = self._redis.get(self._claim_key(token))
        if isinstance(stored_claim, bytes):
            stored_claim = stored_claim.decode("utf-8")
        if stored_claim != claim_id:
            raise RuntimeError("Email registration token claim is no longer owned")

    @staticmethod
    def _token_key(token: str) -> str:
        return f"email_register:token:{token}"

    @classmethod
    def _claim_key(cls, token: str) -> str:
        return f"{cls._token_key(token)}:registration_claim"


class SecureEmailRegistrationCodeGenerator(EmailRegistrationCodeGenerator):
    @override
    def generate(self) -> str:
        return "".join(str(secrets.randbelow(exclusive_upper_bound=10)) for _ in range(6))


class CeleryEmailRegistrationNotificationGateway(EmailRegistrationNotificationGateway):
    @override
    def send_code(self, *, email: str, code: str, language: str) -> None:
        send_email_register_mail_task.delay(language=language, to=email, code=code)

    @override
    def send_account_exists(self, *, email: str, account_name: str, language: str) -> None:
        send_email_register_mail_task_when_account_exist.delay(
            language=language,
            to=email,
            account_name=account_name,
        )


class RateLimiterEmailRegistrationSendLimiter(EmailRegistrationSendLimiter):
    def __init__(self, *, rate_limiter: RateLimiter) -> None:
        self._rate_limiter = rate_limiter

    @override
    def is_limited(self, email: str) -> bool:
        return self._rate_limiter.is_rate_limited(email)

    @override
    def record(self, email: str) -> None:
        self._rate_limiter.increment_rate_limit(email)

    @property
    @override
    def retry_after_minutes(self) -> int:
        return int(self._rate_limiter.time_window / 60)


class RedisEmailRegistrationSecurityGateway(RedisAccountEmailSecurityGateway, EmailRegistrationSecurityGateway):
    def __init__(
        self,
        *,
        redis: RedisClientWrapper,
        login_security: ConsoleAuthSecurityGateway,
        verification_failure_limit: int,
        verification_lockout_duration: int,
    ) -> None:
        super().__init__(
            redis=redis,
            email_send_ip_limit_per_minute=dify_config.EMAIL_SEND_IP_LIMIT_PER_MINUTE,
            verification_failure_limit=verification_failure_limit,
            verification_lockout_duration=verification_lockout_duration,
            verification_key_prefix="email_register_error_rate_limit",
        )
        self._login_security = login_security

    @override
    def reset_login_failures(self, email: str) -> None:
        self._login_security.reset_login_failures(email)


class BillingAccountRegistrationPolicyGateway(AccountRegistrationPolicyGateway):
    def __init__(self, *, enabled: bool) -> None:
        self._enabled = enabled

    @override
    def get_freeze_type(self, email: str) -> str | None:
        if not self._enabled:
            return None
        return BillingService.get_email_freeze_type(email)


class AccountLifecycleRegistrationGateway(AccountRegistrationGateway):
    def __init__(self, *, accounts: AccountService, defer_workspace_creation: bool = False) -> None:
        self._accounts = accounts
        self._defer_workspace_creation = defer_workspace_creation

    @override
    def create(
        self, *, email: str, password: str, interface_language: str, timezone: str | None, ip_address: str
    ) -> str:
        try:
            if self._defer_workspace_creation:
                account = self._accounts.create_account(
                    email=email,
                    name=email,
                    password=password,
                    interface_language=interface_language,
                    timezone=timezone,
                    ip_address=ip_address,
                    check_normalized_email=True,
                    status="uninitialized",
                    registration="self_signup",
                )
            else:
                account = self._accounts.create_account_and_tenant(
                    email=email,
                    name=email,
                    password=password,
                    interface_language=interface_language,
                    timezone=timezone,
                    ip_address=ip_address,
                    check_normalized_email=True,
                )
        except SeatsLimitExceededError as exc:
            raise EmailRegistrationSeatsLimitError from exc
        except WorkspacesLimitExceededError as exc:
            raise EmailRegistrationWorkspaceLimitError from exc
        except (AccountEmailDomainSuspendedError, AccountNormalizedEmailAlreadyInUseError):
            raise
        except AccountRegisterError as exc:
            raise AccountEmailFrozenError from exc
        return account.id

    @override
    def login(self, account_id: str, *, ip_address: str) -> AccountSessionTokens:
        return self._accounts.login(account_id, ip_address=ip_address)
