'use client'

import type { IntegrationSection } from './routes'
import IntegrationsPage from './index'

type IntegrationsSettingProps = {
  section: IntegrationSection
  onSectionChange: (section: IntegrationSection) => void
}

export function IntegrationsSetting({ section, onSectionChange }: IntegrationsSettingProps) {
  return (
    <div className="mx-auto flex h-dvh w-[min(1440px,calc(100vw-48px))] shrink-0 py-6">
      <div className="relative flex min-h-0 w-full shrink-0 overflow-hidden rounded-2xl border border-divider-subtle bg-components-panel-bg shadow-2xl">
        <IntegrationsPage section={section} onSectionChange={onSectionChange} />
      </div>
    </div>
  )
}
