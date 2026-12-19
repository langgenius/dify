'use client'
import type { BillingQuota } from '../quota'
import { useTranslation } from 'react-i18next'
import { PlanUpgradeDialogContent } from '@/app/components/billing/plan-upgrade-dialog-content'
import { UsageInfo } from '@/app/components/billing/usage-info'

type Props = {
  quota: BillingQuota
}

export function TriggerEventsLimitDialogContent({ quota }: Props) {
  const { t } = useTranslation(['billing'])

  return (
    <PlanUpgradeDialogContent
      iconClassName="i-custom-vender-workflow-trigger-all"
      title={t(($) => $['triggerLimitModal.title'], { ns: 'billing' })}
      description={t(($) => $['triggerLimitModal.description'], { ns: 'billing' })}
    >
      <UsageInfo
        className="mt-4 w-full rounded-xl bg-components-panel-on-panel-item-bg"
        name={t(($) => $['triggerLimitModal.usageTitle'], { ns: 'billing' })}
        quota={quota}
      />
    </PlanUpgradeDialogContent>
  )
}
