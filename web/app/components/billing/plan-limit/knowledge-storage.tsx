'use client'

import type { PlanLimitDialogControlProps } from './dialog'
import { useTranslation } from 'react-i18next'
import { PlanLimitDialog } from './dialog'

export function KnowledgeLimitDialog({
  storageLimit,
  canUpgrade,
  ...dialogControl
}: {
  storageLimit: { usage: number; limit: number } | null
  canUpgrade: boolean
} & PlanLimitDialogControlProps) {
  const { t } = useTranslation(['billing'])
  return (
    <PlanLimitDialog
      title={t(
        ($) => $[storageLimit ? 'vectorSpace.createLimitTitle' : 'vectorSpace.documentLimitTitle'],
      )}
      description={
        <>
          {storageLimit && t(($) => $['vectorSpace.createLimitDescription'], storageLimit)}
          {!storageLimit && canUpgrade && t(($) => $['vectorSpace.documentLimitDescription'])}
          {!canUpgrade && <> {t(($) => $['planLimit.contactWorkspaceAdmin'])}</>}
        </>
      }
      upgradeLabelKey={canUpgrade ? undefined : null}
      {...dialogControl}
    />
  )
}
