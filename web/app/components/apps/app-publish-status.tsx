'use client'

import type { AppPartial } from '@dify/contracts/api/console/apps/types.gen'
import { useTranslation } from 'react-i18next'
import { ResourceCardStatus } from '@/app/components/base/resource-card'
import { showsAppPublishStatus } from './app-type'

export function AppPublishStatus({ app }: { app: AppPartial }) {
  const { t } = useTranslation(['workflow'])
  if (!showsAppPublishStatus(app)) return null

  return (
    <ResourceCardStatus data-testid="app-publish-status">
      {t(($) => $['common.unpublished'], { ns: 'workflow' })}
    </ResourceCardStatus>
  )
}
