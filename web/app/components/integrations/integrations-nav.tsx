'use client'

import type { IntegrationSection } from './routes'
import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'
import { IntegrationsDesktopSidebar } from './desktop-sidebar'
import { IntegrationsMobileBar } from './mobile-nav-bar'

type IntegrationsNavigationProps = {
  onSectionChange?: (section: IntegrationSection) => void
  onSwitchToMarketplace: () => void
  section: IntegrationSection
}

export function IntegrationsNavigation({
  onSectionChange,
  onSwitchToMarketplace,
  section,
}: IntegrationsNavigationProps) {
  const isAtLeastMd = useMediaQuery('(width >= 48rem)', { defaultMatches: true })

  return (
    <>
      <IntegrationsMobileBar
        mountInteractive={!isAtLeastMd}
        onSectionChange={onSectionChange}
        onSwitchToMarketplace={onSwitchToMarketplace}
        section={section}
      />
      <IntegrationsDesktopSidebar
        mountActions={isAtLeastMd}
        onSectionChange={onSectionChange}
        onSwitchToMarketplace={onSwitchToMarketplace}
        section={section}
      />
    </>
  )
}
