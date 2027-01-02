import type { ComponentProps } from 'react'
import { useTranslation } from 'react-i18next'

export function KnowledgeSettingsViewOnlyNotice(props: Pick<ComponentProps<'div'>, 'role'>) {
  const { t } = useTranslation(['knowledgeSpace'])

  return (
    <div
      className="mb-3 flex items-center gap-2 rounded-lg border border-components-panel-border bg-background-section px-3 py-2 system-xs-regular text-text-tertiary"
      {...props}
    >
      <span aria-hidden className="i-ri-lock-2-line size-4 shrink-0" />
      {t(($) => $['settings.viewOnly'], { ns: 'knowledgeSpace' })}
    </div>
  )
}
