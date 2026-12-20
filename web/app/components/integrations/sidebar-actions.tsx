'use client'

import type { IntegrationSection } from './routes'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import DebugInfo from '@/app/components/plugins/plugin-page/debug-info'
import InstallPluginMenu from '@/app/components/plugins/plugin-page/install-plugin-menu'
import PluginTasks from '@/app/components/plugins/plugin-page/plugin-tasks'
import { getPluginCategoryBySection } from './hooks/use-integration-nav'
import { useIntegrationPermissions } from './hooks/use-integration-permissions'
import { PermissionQuickPanel } from './permission-quick-panel'
import {
  integrationSidebarInactiveNavItemClassName,
  integrationSidebarNavItemClassName,
} from './sidebar-nav-item-styles'

type IntegrationActionsLayout = 'sidebar' | 'toolbar'

type IntegrationInstallActionsProps = {
  layout?: IntegrationActionsLayout
  onSwitchToMarketplace: () => void
  section: IntegrationSection
}

export function IntegrationInstallActions({
  layout = 'sidebar',
  onSwitchToMarketplace,
  section,
}: IntegrationInstallActionsProps) {
  const { t } = useTranslation(['plugin'])
  const { canInstallPlugin } = useIntegrationPermissions(section)
  const actionRowRef = useRef<HTMLDivElement>(null)
  if (!canInstallPlugin) return null

  const isToolbar = layout === 'toolbar'
  const installLabel = t(($) => $.installAction, { ns: 'plugin' })
  const installContextCategory = getPluginCategoryBySection(section)

  return (
    <div ref={actionRowRef} className={cn('flex shrink-0 items-center', !isToolbar && 'w-full')}>
      <InstallPluginMenu
        rootClassName={isToolbar ? 'shrink-0' : 'min-w-0 flex-1'}
        triggerVariant="primary"
        triggerClassName={
          isToolbar
            ? 'h-8 w-auto shrink-0 gap-1.5 px-2.5 py-0 system-xs-semibold whitespace-nowrap data-popup-open:bg-components-button-primary-bg-hover'
            : 'h-8 w-full min-w-0 justify-start gap-2 px-2.5 py-2 system-sm-medium transition-[width] data-popup-open:bg-components-button-primary-bg-hover'
        }
        triggerLabel={installLabel}
        popupAlign={isToolbar ? 'end' : 'start'}
        popupClassName="w-50"
        installContextCategory={installContextCategory}
        showTriggerArrow={false}
        onSwitchToMarketplaceTab={onSwitchToMarketplace}
      />
      <PluginTasks animatedSlot anchor={() => actionRowRef.current} />
    </div>
  )
}

const sidebarUtilityActionClassName = cn(
  integrationSidebarNavItemClassName,
  integrationSidebarInactiveNavItemClassName,
  'justify-start border-none bg-transparent shadow-none',
)

type IntegrationUtilityActionsProps = {
  layout?: IntegrationActionsLayout
  section?: IntegrationSection
}

export function IntegrationUtilityActions({
  layout = 'sidebar',
  section = 'provider',
}: IntegrationUtilityActionsProps) {
  const { t } = useTranslation(['plugin'])
  const {
    canDebugger,
    handlePermissionChange,
    isPermissionUpdatePending,
    permission,
    showPermissionQuickPanel,
  } = useIntegrationPermissions(section)

  const showPermissions = showPermissionQuickPanel && Boolean(permission)
  if (!canDebugger && !showPermissions) return null

  const isToolbar = layout === 'toolbar'
  const debugLabel = t(($) => $['debugInfo.title'], { ns: 'plugin' })
  const permissionsLabel = t(($) => $['privilege.permissions'], { ns: 'plugin' })

  return (
    <div
      className={cn(
        'flex shrink-0 empty:hidden',
        isToolbar ? 'items-center gap-1.5' : 'w-46 flex-col gap-px pt-2 pb-2.5',
      )}
    >
      {canDebugger && (
        <DebugInfo
          popoverSide={isToolbar ? 'bottom' : 'top'}
          popoverAlign={isToolbar ? 'end' : 'start'}
          triggerVariant="ghost"
          triggerClassName={
            isToolbar
              ? "relative h-8 min-w-8 shrink-0 gap-1 px-2 text-text-tertiary transition-colors duration-150 ease-out hover:bg-state-base-hover hover:text-text-secondary data-popup-open:bg-state-base-hover data-popup-open:text-text-secondary motion-reduce:transition-none pointer-coarse:after:absolute pointer-coarse:after:-inset-x-1 pointer-coarse:after:-inset-y-1.5 pointer-coarse:after:content-['']"
              : sidebarUtilityActionClassName
          }
          triggerContent={
            isToolbar ? (
              <span aria-hidden="true" className="i-ri-bug-line size-4" />
            ) : (
              <>
                <span aria-hidden className="flex size-5 shrink-0 items-center justify-center">
                  <span className="i-ri-bug-line size-4" />
                </span>
                <span className="min-w-0 flex-1 truncate text-start" title={debugLabel}>
                  {debugLabel}
                </span>
              </>
            )
          }
        />
      )}
      {showPermissionQuickPanel && permission && (
        <Popover>
          <PopoverTrigger
            render={
              isToolbar ? (
                <IconButton
                  aria-label={permissionsLabel}
                  size="lg"
                  className="relative transition-colors duration-150 ease-out data-popup-open:bg-state-base-hover data-popup-open:text-text-secondary motion-reduce:transition-none pointer-coarse:after:absolute pointer-coarse:after:-inset-x-1 pointer-coarse:after:-inset-y-1.5 pointer-coarse:after:content-['']"
                >
                  <span aria-hidden="true" className="i-ri-equalizer-2-line size-4" />
                </IconButton>
              ) : (
                <Button variant="ghost" className={sidebarUtilityActionClassName}>
                  <span aria-hidden className="flex size-5 shrink-0 items-center justify-center">
                    <span className="i-ri-equalizer-2-line size-4" />
                  </span>
                  <span className="min-w-0 truncate" title={permissionsLabel}>
                    {permissionsLabel}
                  </span>
                </Button>
              )
            }
          />
          <PopoverContent
            side={isToolbar ? 'bottom' : 'top'}
            align={isToolbar ? 'end' : 'start'}
            sideOffset={4}
            className="border-0 bg-transparent p-0 shadow-none"
          >
            <PermissionQuickPanel
              permission={permission}
              disabled={isPermissionUpdatePending}
              onChange={handlePermissionChange}
            />
          </PopoverContent>
        </Popover>
      )}
    </div>
  )
}
