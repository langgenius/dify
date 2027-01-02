import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'

type ToolProviderScrollAreaProps = {
  children: ReactNode
  isLoading: boolean
}

export function ToolProviderScrollArea({ children, isLoading }: ToolProviderScrollAreaProps) {
  const { t } = useTranslation(['navigation'])

  return (
    <div className="relative flex h-0 shrink-0 grow flex-col overflow-hidden bg-components-panel-bg">
      <div
        aria-label={t(($) => $['menus.tools'], { ns: 'navigation' })}
        aria-busy={isLoading}
        className="flex min-h-0 grow flex-col overflow-y-auto overscroll-contain bg-components-panel-bg outline-none"
        role="region"
        tabIndex={-1}
      >
        {children}
      </div>
    </div>
  )
}
