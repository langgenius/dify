'use client'

import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import { useTranslation } from 'react-i18next'
import { PlanLimitDialog } from '@/app/components/billing/plan-limit/dialog'

export function AppPlanLockDialog({
  canUpgrade,
  handle,
  defaultOpen,
}: Readonly<{
  canUpgrade: boolean
  handle: DialogHandle
  defaultOpen?: boolean
}>) {
  const { t } = useTranslation(['app', 'common'])
  return (
    <PlanLimitDialog
      handle={handle}
      defaultOpen={defaultOpen}
      title={t(($) => $['studio.planLocked.title'], { ns: 'app' })}
      description={
        canUpgrade
          ? t(($) => $['studio.planLocked.upgradeDescription'], { ns: 'app' })
          : t(($) => $['studio.planLocked.contactDescription'], { ns: 'app' })
      }
      dismissLabel={t(($) => $['operation.close'], { ns: 'common' })}
      upgradeLabelKey={canUpgrade ? 'upgradeBtn.encourageShort' : null}
    />
  )
}
