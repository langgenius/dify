'use client'

import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { PlanLimitDialog } from '@/app/components/billing/plan-limit/dialog'

export function AppPlanLockDialog({
  canUpgrade,
  handle,
  defaultOpen,
  isAgent,
  children,
}: Readonly<{
  canUpgrade: boolean
  handle: DialogHandle
  defaultOpen?: boolean
  isAgent?: boolean
  children?: ReactNode
}>) {
  const { t } = useTranslation(['app', 'billing', 'common'])
  const description = isAgent
    ? canUpgrade
      ? t(($) => $['studio.planLocked.agentDescription'], { ns: 'app' })
      : t(($) => $['planLimit.contactWorkspaceAdmin'], { ns: 'billing' })
    : canUpgrade
      ? t(($) => $['studio.planLocked.upgradeDescription'], { ns: 'app' })
      : t(($) => $['studio.planLocked.contactDescription'], { ns: 'app' })
  return (
    <PlanLimitDialog
      handle={handle}
      defaultOpen={defaultOpen}
      title={
        isAgent
          ? t(($) => $['studio.planLocked.agentTitle'], { ns: 'app' })
          : t(($) => $['studio.planLocked.title'], { ns: 'app' })
      }
      description={description}
      dismissLabel={t(($) => $['operation.close'], { ns: 'common' })}
      upgradeLabelKey={canUpgrade ? 'upgradeBtn.encourageShort' : null}
    >
      {children}
    </PlanLimitDialog>
  )
}
