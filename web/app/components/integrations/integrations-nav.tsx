'use client'

import type { IntegrationSection } from './routes'
import { cn } from '@langgenius/dify-ui/cn'
import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { STEP_BY_STEP_TOUR_TARGETS } from '@/app/components/step-by-step-tour/target-registry'
import { IntegrationsDesktopNav } from './desktop-nav'
import { useIntegrationPermissions } from './hooks/use-integration-permissions'
import { IntegrationsMobileNav } from './mobile-nav-bar'
import { IntegrationInstallActions, IntegrationUtilityActions } from './sidebar-actions'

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
  const { t } = useTranslation(['navigation'])
  const desktopTitleId = useId()
  const isAtLeastMd = useMediaQuery('(width >= 48rem)', { defaultMatches: true })
  const { canInstallPlugin, isReferenceSettingLoading } = useIntegrationPermissions(section)
  const reserveInstallActionSlot = canInstallPlugin || isReferenceSettingLoading

  return (
    <div
      className="flex min-h-11 shrink-0 items-center justify-between gap-2 border-b border-divider-burn bg-components-panel-bg px-3 py-1 transition-[width] md:w-50 md:flex-col md:items-end md:justify-start md:gap-0 md:border-e md:border-b-0 md:px-2 md:py-2"
      data-step-by-step-tour-target={STEP_BY_STEP_TOUR_TARGETS.integration}
    >
      <IntegrationsMobileNav
        isAtLeastMd={isAtLeastMd}
        onSectionChange={onSectionChange}
        section={section}
      />
      <div
        className={cn(
          'hidden w-46 shrink-0 items-start ps-2.5 pe-0 md:flex',
          reserveInstallActionSlot ? 'h-14 pt-1 pb-7' : 'mb-3 pt-1 pb-0.5',
        )}
      >
        <div className="flex h-6 min-w-0 flex-1 items-center justify-center">
          <div id={desktopTitleId} className="min-w-0 flex-1 title-2xl-semi-bold text-text-primary">
            {t(($) => $['settings.integrations'], { ns: 'navigation' })}
          </div>
        </div>
      </div>
      <IntegrationInstallActions
        isAtLeastMd={isAtLeastMd}
        onSwitchToMarketplace={onSwitchToMarketplace}
        section={section}
      />
      {!canInstallPlugin && reserveInstallActionSlot && (
        <div aria-hidden="true" className="hidden h-8 w-46 shrink-0 md:mt-0.5 md:block" />
      )}
      <IntegrationsDesktopNav
        onSectionChange={onSectionChange}
        reserveInstallActionSlot={reserveInstallActionSlot}
        section={section}
        titleId={desktopTitleId}
      />
      <IntegrationUtilityActions isAtLeastMd={isAtLeastMd} section={section} />
    </div>
  )
}
