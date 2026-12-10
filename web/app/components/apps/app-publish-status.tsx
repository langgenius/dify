'use client'

import { useTranslation } from 'react-i18next'

export function AppPublishStatus({ id }: { id: string }) {
  const { t } = useTranslation(['workflow'])
  return (
    <span
      id={id}
      data-testid="app-publish-status"
      className="shrink-0 system-xs-regular text-util-colors-warning-warning-700"
    >
      {t(($) => $['common.unpublished'], { ns: 'workflow' })}
    </span>
  )
}
