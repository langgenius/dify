'use client'

import { useTranslation } from 'react-i18next'
import { CardStatus } from '@/app/components/base/card-status'

export function AppPublishStatus({ id }: { id: string }) {
  const { t } = useTranslation(['workflow'])
  return (
    <CardStatus id={id} data-testid="app-publish-status">
      {t(($) => $['common.unpublished'], { ns: 'workflow' })}
    </CardStatus>
  )
}
