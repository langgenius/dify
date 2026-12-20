'use client'

import type { ReactNode } from 'react'
import type { PermissionSettingKey } from './permission-quick-panel'
import type {
  Permissions,
  PermissionType,
  PluginCategoryEnum,
} from '@/app/components/plugins/types'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import DebugInfo from '@/app/components/plugins/plugin-page/debug-info'
import InstallPluginMenu from '@/app/components/plugins/plugin-page/install-plugin-menu'
import PluginTasks from '@/app/components/plugins/plugin-page/plugin-tasks'
import { PermissionQuickPanel } from './permission-quick-panel'
import {
  integrationSidebarInactiveNavItemClassName,
  integrationSidebarNavItemClassName,
} from './sidebar-nav-item-styles'

type PermissionTooltipWrapperProps = {
  children: ReactNode
  className?: string
  content: string
  show: boolean
}

function PermissionTooltipWrapper({
  children,
  className,
  content,
  show,
}: PermissionTooltipWrapperProps) {
  const trigger = (
    <span className={cn('inline-flex', className)}>
      {children}
      {show && <span className="sr-only">{content}</span>}
    </span>
  )

  if (!show) return trigger

  return (
    <Tooltip>
      <TooltipTrigger render={trigger} />
      <TooltipContent side="bottom">{content}</TooltipContent>
    </Tooltip>
  )
}

type IntegrationInstallActionsProps = {
  canManagement: boolean
  installContextCategory?: PluginCategoryEnum
  onSwitchToMarketplace: () => void
}

export function IntegrationSidebarActions(props: IntegrationInstallActionsProps) {
  return <IntegrationInstallActions {...props} compact={false} />
}

export function IntegrationMobileInstallActions(props: IntegrationInstallActionsProps) {
  return <IntegrationInstallActions {...props} compact />
}

function IntegrationInstallActions({
  canManagement,
  compact,
  installContextCategory,
  onSwitchToMarketplace,
}: IntegrationInstallActionsProps & { compact: boolean }) {
  const { t } = useTranslation(['plugin'])
  const actionRowRef = useRef<HTMLDivElement>(null)
  const installLabel = t(($) => $.installAction, { ns: 'plugin' })
  const permissionTooltip = t(($) => $['privilege.noInstallPermissionTooltip'], { ns: 'plugin' })

  return (
    <div ref={actionRowRef} className={cn('flex shrink-0 items-center', !compact && 'w-full')}>
      <PermissionTooltipWrapper
        show={!canManagement}
        content={permissionTooltip}
        className={compact ? 'shrink-0' : 'min-w-0 flex-1'}
      >
        <InstallPluginMenu
          disabled={!canManagement}
          rootClassName={compact ? 'shrink-0' : 'w-full'}
          triggerVariant="primary"
          triggerClassName={
            compact
              ? 'h-8 w-auto shrink-0 gap-1.5 px-2.5 py-0 system-xs-semibold whitespace-nowrap data-popup-open:bg-components-button-primary-bg-hover'
              : 'h-8 w-full min-w-0 justify-start gap-2 px-2.5 py-2 system-sm-medium transition-[width] data-popup-open:bg-components-button-primary-bg-hover'
          }
          triggerLabel={installLabel}
          popupAlign={compact ? 'end' : 'start'}
          popupClassName="w-50"
          installContextCategory={installContextCategory}
          showTriggerArrow={false}
          onSwitchToMarketplaceTab={onSwitchToMarketplace}
        />
      </PermissionTooltipWrapper>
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
  canDebugger: boolean
  permission?: Permissions
  showPermissionQuickPanel: boolean
  permissionUpdatePending?: boolean
  onPermissionChange: (key: PermissionSettingKey, value: PermissionType) => void
}

export function IntegrationSidebarUtilityActions(props: IntegrationUtilityActionsProps) {
  return <IntegrationUtilityActions {...props} compact={false} />
}

export function IntegrationMobileUtilityActions(props: IntegrationUtilityActionsProps) {
  return <IntegrationUtilityActions {...props} compact />
}

function IntegrationUtilityActions({
  canDebugger,
  compact,
  permission,
  showPermissionQuickPanel,
  permissionUpdatePending = false,
  onPermissionChange,
}: IntegrationUtilityActionsProps & { compact: boolean }) {
  const { t } = useTranslation(['plugin'])
  const debugLabel = t(($) => $['debugInfo.title'], { ns: 'plugin' })
  const permissionsLabel = t(($) => $['privilege.permissions'], { ns: 'plugin' })

  return (
    <div
      className={cn(
        'flex shrink-0 empty:hidden',
        compact ? 'items-center gap-0.5' : 'w-46 flex-col gap-px pt-2 pb-2.5',
      )}
    >
      {canDebugger &&
        (compact ? (
          <DebugInfo iconOnly popoverSide="bottom" popoverAlign="end" />
        ) : (
          <DebugInfo
            triggerVariant="ghost"
            triggerClassName={sidebarUtilityActionClassName}
            triggerContent={
              <>
                <span aria-hidden className="flex size-5 shrink-0 items-center justify-center">
                  <span className="i-ri-bug-line size-4" />
                </span>
                <span className="min-w-0 flex-1 truncate text-start" title={debugLabel}>
                  {debugLabel}
                </span>
              </>
            }
          />
        ))}
      {showPermissionQuickPanel && permission && (
        <Popover>
          <PopoverTrigger
            render={
              compact ? (
                <IconButton aria-label={permissionsLabel} size="lg">
                  <span aria-hidden="true" className="i-ri-equalizer-2-line size-4" />
                </IconButton>
              ) : (
                <Button variant="ghost" className={sidebarUtilityActionClassName}>
                  <span aria-hidden className="flex size-5 shrink-0 items-center justify-center">
                    <span className="i-ri-equalizer-2-line size-4" />
                  </span>
                  <span className="min-w-0 truncate">{permissionsLabel}</span>
                </Button>
              )
            }
          />
          <PopoverContent
            side={compact ? 'bottom' : 'top'}
            align={compact ? 'end' : 'start'}
            sideOffset={4}
            className="border-0 bg-transparent p-0 shadow-none"
          >
            <PermissionQuickPanel
              permission={permission}
              disabled={permissionUpdatePending}
              onChange={onPermissionChange}
            />
          </PopoverContent>
        </Popover>
      )}
    </div>
  )
}
