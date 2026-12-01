'use client'

import type { PlanLimitDialogControlProps } from './dialog'
import { Trans, useTranslation } from 'react-i18next'
import { PlanLimitDialog } from './dialog'

export function KnowledgeStorageLimitDialog({
  limit,
  canUpgrade,
  ...dialogControl
}: {
  limit: number
  canUpgrade: boolean
} & PlanLimitDialogControlProps) {
  const { t } = useTranslation(['billing'])
  return (
    <PlanLimitDialog
      title={t(($) => $['vectorSpace.createLimitTitle'])}
      description={
        canUpgrade ? (
          <Trans
            ns="billing"
            i18nKey={($) => $['vectorSpace.createLimitDescription']}
            values={{ limit }}
            components={{ strong: <strong className="font-semibold" /> }}
          />
        ) : (
          t(($) => $['planLimit.contactWorkspaceAdmin'])
        )
      }
      upgradeLabelKey={canUpgrade ? undefined : null}
      {...dialogControl}
    />
  )
}
