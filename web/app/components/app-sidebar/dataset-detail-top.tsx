'use client'

import { useTranslation } from 'react-i18next'
import { DetailSidebarTop } from '@/app/components/detail-sidebar/top'

type DatasetDetailTopProps = {
  expand: boolean
  onToggle: () => void
}

export function DatasetDetailTop({ expand, onToggle }: DatasetDetailTopProps) {
  const { t } = useTranslation(['navigation'])

  return (
    <DetailSidebarTop
      expand={expand}
      onToggle={onToggle}
      returnHref="/datasets"
      returnLabel={t(($) => $['menus.datasets'], { ns: 'navigation' })}
    />
  )
}
