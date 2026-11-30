"""Read the on-disk signup binding used by the isolated agent-dev canary."""

from sqlalchemy import and_, func, select

from core.db.session_factory import session_factory
from enums.account import TenantAccountRole
from enums.model_billing import ModelBillingSource
from models.account import Account, AccountStatus, Tenant, TenantAccountJoin, TenantStatus
from models.model_billing import TenantModelBillingProfile
from models.tokener import AccountTokenerSignupIntent, TenantTokenerIntegration

CANARY_STAGING_PROVIDER = "langgenius/tokener-staging/tokener"
CANARY_STAGING_PLUGIN_PREFIX = "langgenius/tokener-staging:"
CANARY_BILLING_URL = "http://tokener-hosted-billing-candidate:8081"
POSTED_SIGNUP_CANARY_BILLING_URL = "http://tokener-posted-signup-billing-candidate:8081"


def owns_posted_signup_canary(tenant_id: str, *, email: str, plugin_unique_identifier: str) -> bool:
    """Read the exact email's consumed intent, owner membership and staging pin for one tenant.

    The caller supplies the normalized operator email and the trusted staging UID.
    The one-use intent is the durable first-workspace proof on this dev schema;
    later workspaces cannot consume it again. No emails, plugin UIDs or credentials
    leave this read. False means this tenant did not consume that account's intent.
    A matching but invalid binding or query failure must not permit shared funding.
    """
    stmt = (
        select(
            Account.status,
            Tenant.status,
            TenantAccountJoin.role,
            AccountTokenerSignupIntent.consumed_at,
            AccountTokenerSignupIntent.plugin_unique_identifier,
            TenantModelBillingProfile.model_billing_source,
            TenantTokenerIntegration.plugin_unique_identifier,
        )
        .select_from(AccountTokenerSignupIntent)
        .join(Account, Account.id == AccountTokenerSignupIntent.account_id)
        .outerjoin(Tenant, Tenant.id == AccountTokenerSignupIntent.consumed_tenant_id)
        .outerjoin(
            TenantAccountJoin,
            and_(
                TenantAccountJoin.tenant_id == AccountTokenerSignupIntent.consumed_tenant_id,
                TenantAccountJoin.account_id == AccountTokenerSignupIntent.account_id,
            ),
        )
        .outerjoin(
            TenantModelBillingProfile,
            TenantModelBillingProfile.tenant_id == AccountTokenerSignupIntent.consumed_tenant_id,
        )
        .outerjoin(
            TenantTokenerIntegration,
            TenantTokenerIntegration.tenant_id == AccountTokenerSignupIntent.consumed_tenant_id,
        )
        .where(AccountTokenerSignupIntent.consumed_tenant_id == tenant_id, func.lower(Account.email) == email)
    )
    with session_factory.create_session() as session:
        row = session.execute(stmt).one_or_none()
    if row is None:
        return False

    account_status, tenant_status, role, consumed_at, signup_uid, billing_source, integration_uid = row
    if (
        account_status != AccountStatus.ACTIVE
        or tenant_status != TenantStatus.NORMAL
        or role != TenantAccountRole.OWNER
        or consumed_at is None
        or signup_uid != plugin_unique_identifier
        or integration_uid != plugin_unique_identifier
        or billing_source != ModelBillingSource.TOKENER
    ):
        raise ValueError("Invalid posted signup canary binding.")
    return True


def signup_used_staging_package(tenant_id: str) -> bool:
    """Check the durable self-signup intent, not the current email or installed plugins.

    No legacy migration can create this proof. A read failure propagates so a
    caller cannot treat an unknown binding as authorization to the shared wallet.
    """
    with session_factory.create_session() as session:
        identifier = session.scalar(
            select(AccountTokenerSignupIntent.plugin_unique_identifier).where(
                AccountTokenerSignupIntent.consumed_tenant_id == tenant_id,
            )
        )
    return identifier is not None and identifier.startswith(CANARY_STAGING_PLUGIN_PREFIX)
