'use client'

import type { PermissionSettingKey } from './permission-quick-panel'
import type { IntegrationSection } from './routes'
import type { IntegrationSidebarNavItemData } from './sidebar-nav-item'
import type {
  Permissions,
  PermissionType,
  PluginCategoryEnum,
} from '@/app/components/plugins/types'
import { cn } from '@langgenius/dify-ui/cn'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { STEP_BY_STEP_TOUR_TARGETS } from '@/app/components/step-by-step-tour/target-registry'
import { toolCategoryBySection } from './routes'
import { IntegrationSidebarActions, IntegrationSidebarUtilityActions } from './sidebar-actions'
import { IntegrationSidebarNavItem } from './sidebar-nav-item'
import {
  integrationSidebarInactiveNavItemClassName,
  integrationSidebarNavItemClassName,
} from './sidebar-nav-item-styles'
import { ToolsDisclosureIcon } from './tools-disclosure-icon'

type IntegrationsDesktopSidebarProps = {
  canDebugger: boolean
  canInstallPlugin: boolean
  customEndpointItem: IntegrationSidebarNavItemData
  dataSourceItem: IntegrationSidebarNavItemData
  fileScanItem: IntegrationSidebarNavItemData | null
  installContextCategory?: PluginCategoryEnum
  isPermissionUpdatePending: boolean
  mountActions: boolean
  onPermissionChange: (key: PermissionSettingKey, value: PermissionType) => void
  onSectionChange?: (section: IntegrationSection) => void
  onSwitchToMarketplace: () => void
  onToolsExpand: () => void
  permission?: Permissions
  providerItem: IntegrationSidebarNavItemData
  reserveInstallActionSlot: boolean
  secondaryItems: IntegrationSidebarNavItemData[]
  section: IntegrationSection
  showInstallAction: boolean
  showPermissionQuickPanel: boolean
  showUtilityActions: boolean
  toolItems: IntegrationSidebarNavItemData[]
}

const toolsNavItemClassName = cn(
  integrationSidebarNavItemClassName,
  integrationSidebarInactiveNavItemClassName,
  'group/collapsible',
)

export function IntegrationsDesktopSidebar({
  canDebugger,
  canInstallPlugin,
  customEndpointItem,
  dataSourceItem,
  fileScanItem,
  installContextCategory,
  isPermissionUpdatePending,
  mountActions,
  onPermissionChange,
  onSectionChange,
  onSwitchToMarketplace,
  onToolsExpand,
  permission,
  providerItem,
  reserveInstallActionSlot,
  secondaryItems,
  section,
  showInstallAction,
  showPermissionQuickPanel,
  showUtilityActions,
  toolItems,
}: IntegrationsDesktopSidebarProps) {
  const { t } = useTranslation(['navigation'])
  const titleId = useId()
  const isToolSection = Boolean(toolCategoryBySection[section])
  const [isToolsExpanded, setIsToolsExpanded] = useState(isToolSection)
  const [wasToolSection, setWasToolSection] = useState(isToolSection)
  if (wasToolSection !== isToolSection) {
    setWasToolSection(isToolSection)
    if (isToolSection) setIsToolsExpanded(true)
  }

  const handleToolsOpenChange = (open: boolean) => {
    setIsToolsExpanded(open)
    if (open && section !== 'builtin') onToolsExpand()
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
        {mountActions && showInstallAction && (
          <IntegrationSidebarActions
            canManagement={canInstallPlugin}
            installContextCategory={installContextCategory}
            onSwitchToMarketplace={onSwitchToMarketplace}
          />
        )}
        {!(mountActions && showInstallAction) && reserveInstallActionSlot && (
          <div aria-hidden="true" className="h-8 w-full shrink-0" />
        )}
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
          <IntegrationSidebarNavItem
            item={dataSourceItem}
            onSelect={onSectionChange}
            section={section}
          />
          {secondaryItems.map((item) => (
            <IntegrationSidebarNavItem
              key={item.label}
              item={item}
              onSelect={onSectionChange}
              section={section}
            />
          ))}
          <IntegrationSidebarNavItem
            item={customEndpointItem}
            onSelect={onSectionChange}
            section={section}
          />
          {fileScanItem && (
            <IntegrationSidebarNavItem
              item={fileScanItem}
              onSelect={onSectionChange}
              section={section}
            />
          )}
        </nav>
      </div>
      {mountActions && showUtilityActions && (
        <IntegrationSidebarUtilityActions
          canDebugger={canDebugger}
          permission={permission}
          showPermissionQuickPanel={showPermissionQuickPanel}
          permissionUpdatePending={isPermissionUpdatePending}
          onPermissionChange={onPermissionChange}
        />
      )}
    </div>
  )
}
