'use client'

import { useTranslation } from 'react-i18next'
import { useStudioListHref } from '@/app/components/apps/list-navigation-state'
import { DetailSidebarTop } from '@/app/components/detail-sidebar/top'

type AppDetailTopProps = {
  expand: boolean
  onToggle: () => void
}

export function AppDetailTop({ expand, onToggle }: AppDetailTopProps) {
  const { t } = useTranslation(['navigation'])
  const appsHref = useStudioListHref('/apps')

  return (
    <DetailSidebarTop
      expand={expand}
      onToggle={onToggle}
      returnHref={appsHref}
      returnLabel={t(($) => $['menus.apps'], { ns: 'navigation' })}
    />
  )
}
