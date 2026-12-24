import type { ReactNode } from 'react'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { SkillBuilderGridTexture } from './grid-texture'

export function SkillBuilderPanelFrame({
  actions,
  children,
}: {
  actions?: ReactNode
  children: ReactNode
}) {
  const { t } = useTranslation(['skill'])
  const titleId = useId()

  return (
    <section
      aria-labelledby={titleId}
      className="relative my-1 me-1 flex w-99 shrink-0 flex-col overflow-hidden rounded-lg inset-ring-[0.5px] inset-ring-divider-subtle"
    >
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 bg-linear-to-b from-background-gradient-bg-fill-chat-bg-1 to-background-gradient-bg-fill-chat-bg-2"
      />
      <SkillBuilderGridTexture
        aria-hidden
        className="pointer-events-none absolute inset-s-0 bottom-0 origin-center scale-y-[-1]"
      />
      <SkillBuilderGridTexture
        aria-hidden
        className="pointer-events-none absolute inset-s-0 top-0"
      />
      <div className="relative flex h-12 shrink-0 items-center justify-between gap-2 ps-4 pe-3">
        <h2 id={titleId} className="system-xs-semibold-uppercase text-text-secondary">
          {t(($) => $['skillManagement.detail.builder.title'])}
        </h2>
        {actions}
      </div>
      {children}
    </section>
  )
}
