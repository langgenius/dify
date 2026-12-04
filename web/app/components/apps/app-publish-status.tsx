'use client'

import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'

export function AppPublishStatus({ id, published }: { id: string; published: boolean }) {
  const { t } = useTranslation(['workflow'])
  return (
    <span
      id={id}
      data-testid="app-publish-status"
      className={cn(
        'shrink-0 system-xs-regular',
        published ? 'text-util-colors-green-green-700' : 'text-util-colors-warning-warning-700',
      )}
    >
      {published
        ? t(($) => $['common.published'], { ns: 'workflow' })
        : t(($) => $['common.unpublished'], { ns: 'workflow' })}
    </span>
  )
}
