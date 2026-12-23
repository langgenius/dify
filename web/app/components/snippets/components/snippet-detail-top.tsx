'use client'

import { useTranslation } from 'react-i18next'
import { useStudioListHref } from '@/app/components/apps/list-navigation-state'
import { DetailSidebarTop } from '@/app/components/detail-sidebar/top'

type SnippetDetailTopProps = {
  expand: boolean
  onToggle: () => void
}

export function SnippetDetailTop({ expand, onToggle }: SnippetDetailTopProps) {
  const { t } = useTranslation(['workflow'])
  const snippetsHref = useStudioListHref('/snippets')

  return (
    <DetailSidebarTop
      expand={expand}
      onToggle={onToggle}
      returnHref={snippetsHref}
      returnLabel={t(($) => $['tabs.snippets'], { ns: 'workflow' })}
    />
  )
}
