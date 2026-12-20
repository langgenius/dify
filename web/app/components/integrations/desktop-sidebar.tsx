'use client'

import type { IntegrationSection } from './routes'
import { cn } from '@langgenius/dify-ui/cn'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { STEP_BY_STEP_TOUR_TARGETS } from '@/app/components/step-by-step-tour/target-registry'
import { useRouter } from '@/next/navigation'
import { useIntegrationNav } from './hooks/use-integration-nav'
import { useIntegrationPermissions } from './hooks/use-integration-permissions'
import { buildIntegrationPath, toolCategoryBySection } from './routes'
import { IntegrationInstallActions, IntegrationUtilityActions } from './sidebar-actions'
import { IntegrationSidebarNavItem } from './sidebar-nav-item'
import {
  integrationSidebarInactiveNavItemClassName,
  integrationSidebarNavItemClassName,
} from './sidebar-nav-item-styles'
import { ToolsDisclosureIcon } from './tools-disclosure-icon'

type IntegrationsDesktopSidebarProps = {
  mountActions: boolean
  onSectionChange?: (section: IntegrationSection) => void
  onSwitchToMarketplace: () => void
  section: IntegrationSection
}

const toolsNavItemClassName = cn(
  integrationSidebarNavItemClassName,
  integrationSidebarInactiveNavItemClassName,
  'group/collapsible',
)

export function IntegrationsDesktopSidebar({
  mountActions,
  onSectionChange,
  onSwitchToMarketplace,
  section,
}: IntegrationsDesktopSidebarProps) {
  const { t } = useTranslation(['navigation'])
  const router = useRouter()
  const titleId = useId()
  const { canInstallPlugin, isReferenceSettingLoading } = useIntegrationPermissions(section)
  const {
    customEndpointItem,
    dataSourceItem,
    fileScanItem,
    providerItem,
    secondaryItems,
    toolItems,
  } = useIntegrationNav(section)

  const isToolSection = Boolean(toolCategoryBySection[section])
  const [isToolsExpanded, setIsToolsExpanded] = useState(isToolSection)
  const [wasToolSection, setWasToolSection] = useState(isToolSection)
  if (wasToolSection !== isToolSection) {
    setWasToolSection(isToolSection)
    if (isToolSection) setIsToolsExpanded(true)
  }

  const reserveInstallActionSlot = canInstallPlugin || isReferenceSettingLoading
  const showInstallPlaceholder = reserveInstallActionSlot && !(mountActions && canInstallPlugin)
  const remainingItems = [
    dataSourceItem,
    ...secondaryItems,
    customEndpointItem,
    ...(fileScanItem ? [fileScanItem] : []),
  ]

  const handleToolsOpenChange = (open: boolean) => {
    setIsToolsExpanded(open)
    if (!open || section === 'builtin') return
    if (onSectionChange) {
      onSectionChange('builtin')
      return
    }
    router.push(buildIntegrationPath('builtin'))
  }

  return (
    <div
      className="flex w-50 shrink-0 flex-col items-end border-e border-divider-burn bg-components-panel-bg px-2 py-2 transition-[width] max-md:hidden"
      data-step-by-step-tour-target={STEP_BY_STEP_TOUR_TARGETS.integration}
    >
      <div className="flex min-h-0 w-46 flex-1 flex-col gap-0.5 pb-4">
        <div
          className={cn(
            'flex shrink-0 items-start ps-2.5 pe-0',
            reserveInstallActionSlot ? 'h-14 pt-1 pb-7' : 'mb-3 pt-1 pb-0.5',
          )}
        >
          <div className="flex h-6 min-w-0 flex-1 items-center justify-center">
            <div id={titleId} className="min-w-0 flex-1 title-2xl-semi-bold text-text-primary">
              {t(($) => $['settings.integrations'], { ns: 'navigation' })}
            </div>
          </div>
        </div>
        {mountActions && (
          <IntegrationInstallActions
            layout="sidebar"
            onSwitchToMarketplace={onSwitchToMarketplace}
            section={section}
          />
        )}
        {showInstallPlaceholder && <div aria-hidden="true" className="h-8 w-full shrink-0" />}
        <nav
          aria-labelledby={titleId}
          className={cn('shrink-0 space-y-px', reserveInstallActionSlot ? 'mt-6' : 'py-4')}
        >
          <IntegrationSidebarNavItem
            item={providerItem}
            onSelect={onSectionChange}
            section={section}
          />
          <Collapsible open={isToolsExpanded} onOpenChange={handleToolsOpenChange}>
            <CollapsibleTrigger
              className={cn(
                toolsNavItemClassName,
                'min-h-8 touch-manipulation justify-between border-none bg-transparent select-none data-panel-open:text-components-menu-item-text',
              )}
            >
              <span aria-hidden className="flex size-5 shrink-0 items-center justify-center">
                <ToolsDisclosureIcon className="h-3.5 w-3 group-hover/collapsible:hidden group-focus-visible/collapsible:hidden" />
                <span className="i-ri-arrow-down-s-line hidden size-4 transition-transform duration-100 ease-out group-hover/collapsible:inline-block group-focus-visible/collapsible:inline-block group-data-panel-open/collapsible:rotate-180 motion-reduce:transition-none" />
              </span>
              <span className="min-w-0 flex-1 truncate">
                {t(($) => $['menus.tools'], { ns: 'navigation' })}
              </span>
            </CollapsibleTrigger>
            <CollapsiblePanel className="relative space-y-px before:absolute before:inset-s-[17.5px] before:-top-px before:bottom-0 before:w-px before:bg-divider-regular">
              {toolItems.map((item) => (
                <IntegrationSidebarNavItem
                  key={item.label}
                  item={item}
                  onSelect={onSectionChange}
                  section={section}
                />
              ))}
            </CollapsiblePanel>
          </Collapsible>
          {remainingItems.map((item) => (
            <IntegrationSidebarNavItem
              key={item.label}
              item={item}
              onSelect={onSectionChange}
              section={section}
            />
          ))}
        </nav>
      </div>
      {mountActions && <IntegrationUtilityActions layout="sidebar" section={section} />}
    </div>
  )
}
