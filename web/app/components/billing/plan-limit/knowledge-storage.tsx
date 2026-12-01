'use client'

import { Trans, useTranslation } from 'react-i18next'
import { PlanLimitDialog } from './dialog'

export function KnowledgeStorageLimitDialog({
  limit,
  open,
  onClose,
}: {
  limit: number
  open: boolean
  onClose: () => void
}) {
  const { t } = useTranslation(['billing'])
  return (
    <PlanLimitDialog
      title={t(($) => $['vectorSpace.createLimitTitle'])}
      description={
        <Trans
          ns="billing"
          i18nKey={($) => $['vectorSpace.createLimitDescription']}
          values={{ limit }}
          components={{ strong: <strong /> }}
        />
      }
      open={open}
      onClose={onClose}
    />
  )
}
