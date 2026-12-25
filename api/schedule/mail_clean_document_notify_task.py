import logging
import time
from collections import defaultdict

import click
from celery import shared_task
from sqlalchemy import select

from configs import dify_config
from core.db.session_factory import session_factory
from enums import CloudPlan
from extensions.celery_beat import MAIL_CLEAN_DOCUMENT_NOTIFY_TASK
from extensions.ext_mail import mail
from libs.email_i18n import EmailType, get_email_i18n_service
from models import Account, Tenant, TenantAccountJoin
from models.dataset import Dataset, DatasetAutoDisableLog
from services.feature_service import FeatureService

logger = logging.getLogger(__name__)


@shared_task(name=MAIL_CLEAN_DOCUMENT_NOTIFY_TASK.name, queue=MAIL_CLEAN_DOCUMENT_NOTIFY_TASK.queue)
def mail_clean_document_notify_task():
    """Notify workspace owners of newly disabled documents in their preferred language.

    The task groups unnotified logs by workspace and passes document counts as data for
    localized rendering. It commits the notification markers after processing the batch.
    """
    if not mail.is_inited():
        return

    logger.info(click.style("Start send document clean notify mail", fg="green"))
    start_at = time.perf_counter()

    # send document clean notify mail
    try:
        with session_factory.create_session() as session:
            dataset_auto_disable_logs = session.scalars(
                select(DatasetAutoDisableLog).where(DatasetAutoDisableLog.notified.is_(False))
            ).all()
            # group by tenant_id
            dataset_auto_disable_logs_map: dict[str, list[DatasetAutoDisableLog]] = defaultdict(list)
            for dataset_auto_disable_log in dataset_auto_disable_logs:
                if dataset_auto_disable_log.tenant_id not in dataset_auto_disable_logs_map:
                    dataset_auto_disable_logs_map[dataset_auto_disable_log.tenant_id] = []
                dataset_auto_disable_logs_map[dataset_auto_disable_log.tenant_id].append(dataset_auto_disable_log)
            url = f"{dify_config.CONSOLE_WEB_URL}/datasets"
            for tenant_id, tenant_dataset_auto_disable_logs in dataset_auto_disable_logs_map.items():
                plan = FeatureService.get_workspace_plan(tenant_id)
                if plan is not None and plan != CloudPlan.SANDBOX:
                    knowledge_details: list[tuple[str, int]] = []
                    # check tenant
                    tenant = session.scalar(select(Tenant).where(Tenant.id == tenant_id))
                    if not tenant:
                        continue
                    # check current owner
                    current_owner_join = session.scalar(
                        select(TenantAccountJoin)
                        .where(TenantAccountJoin.tenant_id == tenant.id, TenantAccountJoin.role == "owner")
                        .limit(1)
                    )
                    if not current_owner_join:
                        continue
                    account = session.scalar(select(Account).where(Account.id == current_owner_join.account_id))
                    if not account:
                        continue

                    dataset_auto_dataset_map = {}  # type: ignore
                    for dataset_auto_disable_log in tenant_dataset_auto_disable_logs:
                        if dataset_auto_disable_log.dataset_id not in dataset_auto_dataset_map:
                            dataset_auto_dataset_map[dataset_auto_disable_log.dataset_id] = []
                        dataset_auto_dataset_map[dataset_auto_disable_log.dataset_id].append(
                            dataset_auto_disable_log.document_id
                        )

                    for dataset_id, document_ids in dataset_auto_dataset_map.items():
                        dataset = session.scalar(select(Dataset).where(Dataset.id == dataset_id))
                        if dataset:
                            knowledge_details.append((dataset.name, len(document_ids)))
                    if knowledge_details:
                        email_service = get_email_i18n_service()
                        email_service.send_email(
                            email_type=EmailType.DOCUMENT_CLEAN_NOTIFY,
                            language_code=account.interface_language or "en-US",
                            to=account.email,
                            template_context={
                                "userName": account.email,
                                "knowledge_details": knowledge_details,
                                "url": url,
                            },
                        )

                # update notified to True
                for dataset_auto_disable_log in tenant_dataset_auto_disable_logs:
                    dataset_auto_disable_log.notified = True
            session.commit()
        end_at = time.perf_counter()
        logger.info(click.style(f"Send document clean notify mail succeeded: latency: {end_at - start_at}", fg="green"))
    except Exception:
        logger.exception("Send document clean notify mail failed")
