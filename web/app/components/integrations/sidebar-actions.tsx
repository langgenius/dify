import type { PermissionSettingKey } from './permission-quick-panel'
import type { IntegrationSection } from './routes'
import type { PermissionType } from '@/app/components/plugins/types'
import { Button } from '@langgenius/dify-ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useMutation, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { usePluginAccess } from '@/app/components/plugins/plugin-access'
import { DebugInfoContent } from '@/app/components/plugins/plugin-page/debug-info'
import InstallPluginMenu from '@/app/components/plugins/plugin-page/install-plugin-menu'
import PluginTasks from '@/app/components/plugins/plugin-page/plugin-tasks'
import { PluginUpgradeBadge } from '@/app/components/plugins/plugin-page/plugin-upgrade-badge'
import { useOpenPluginPricing } from '@/app/components/plugins/plugin-page/use-open-plugin-pricing'
import { useMarketplace } from '@/features/marketplace/client'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import { getPluginCategoryBySection } from './hooks/use-integration-nav'
import { PermissionQuickPanel } from './permission-quick-panel'
import { buildMarketplaceUrlPathByIntegrationSection } from './routes'

type IntegrationInstallActionsProps = {
  isAtLeastMd?: boolean
  section: IntegrationSection
}

export function IntegrationInstallActions({
  isAtLeastMd = true,
  section,
}: IntegrationInstallActionsProps) {
  const { t } = useTranslation(['plugin'])
  const { canInstall, canUpdate } = usePluginAccess()
  const marketplace = useMarketplace()
  const actionRowRef = useRef<HTMLDivElement>(null)
  if (!canInstall && !canUpdate) return null

  const installLabel = t(($) => $.installAction, { ns: 'plugin' })
  const installContextCategory = getPluginCategoryBySection(section)

  return (
    <div ref={actionRowRef} className="flex shrink-0 items-center empty:hidden md:mt-0.5 md:w-46">
      {canInstall && (
        <InstallPluginMenu
          rootClassName="shrink-0 md:min-w-0 md:flex-1"
          triggerVariant="primary"
          triggerClassName="h-8 w-auto shrink-0 gap-1.5 px-2.5 py-0 system-xs-semibold whitespace-nowrap data-popup-open:bg-components-button-primary-bg-hover md:w-full md:min-w-0 md:justify-start md:gap-2 md:py-2 md:system-sm-medium md:transition-[width]"
          triggerLabel={installLabel}
          popupAlign={isAtLeastMd ? 'start' : 'end'}
          installContextCategory={installContextCategory}
          marketplaceHref={marketplace?.page(buildMarketplaceUrlPathByIntegrationSection(section))}
        />
      )}
      <PluginTasks animatedSlot={canInstall} anchor={() => actionRowRef.current} />
    </div>
  )
}

const utilityActionTriggerClassName =
  "relative h-8 min-w-8 shrink-0 gap-1 rounded-lg px-2 text-text-tertiary transition-colors duration-150 ease-out hover:bg-state-base-hover hover:text-text-secondary data-popup-open:bg-state-base-hover data-popup-open:text-text-secondary motion-reduce:transition-none pointer-coarse:after:absolute pointer-coarse:after:-inset-x-1 pointer-coarse:after:-inset-y-1.5 pointer-coarse:after:content-[''] md:w-full md:justify-start md:gap-2 md:border-none md:bg-transparent md:py-1 md:ps-2 md:pe-1 md:text-start md:system-sm-medium md:text-components-menu-item-text md:shadow-none md:-outline-offset-2 md:hover:text-components-menu-item-text-hover md:data-popup-open:text-components-menu-item-text-hover pointer-coarse:md:after:content-none"

function deniesPluginDebugging(features: object) {
  return 'can_debug_plugin' in features && features.can_debug_plugin === false
}

function DebugAction({
  popoverAlign,
  popoverSide,
}: {
  popoverAlign: 'start' | 'end'
  popoverSide: 'top' | 'bottom'
}) {
  const { t } = useTranslation(['plugin'])
  const openPricing = useOpenPluginPricing()
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const { data: features } = useSuspenseQuery(consoleQuery.features.get.queryOptions())
  const isAvailable =
    !deniesPluginDebugging(systemFeatures) &&
    !deniesPluginDebugging(features) &&
    features.plugin_debug_enabled === true
  const title = t(($) => $['debugInfo.title'], { ns: 'plugin' })

  if (!isAvailable) {
    if (systemFeatures.deployment_edition !== 'CLOUD') return null

    return (
      <Button variant="ghost" className={utilityActionTriggerClassName} onClick={openPricing}>
        <DebugLabel title={title} />
        <PluginUpgradeBadge />
      </Button>
    )
  }

  return (
    <Popover>
      <PopoverTrigger
        render={
          <Button variant="ghost" className={utilityActionTriggerClassName}>
            <DebugLabel title={title} />
          </Button>
        }
      />
      <DebugInfoContent side={popoverSide} align={popoverAlign} />
    </Popover>
  )
}

function DebugLabel({ title }: { title: string }) {
  return (
    <>
      <span aria-hidden="true" className="flex shrink-0 items-center justify-center md:size-5">
        <span className="i-ri-bug-line size-4" />
      </span>
      <span className="max-md:sr-only md:min-w-0 md:flex-1 md:truncate md:text-start" title={title}>
        {title}
      </span>
    </>
  )
}

type IntegrationUtilityActionsProps = {
  isAtLeastMd?: boolean
}

export function IntegrationUtilityActions({ isAtLeastMd = true }: IntegrationUtilityActionsProps) {
  const { canDebug, canSetPolicy } = usePluginAccess()
  if (!canDebug && !canSetPolicy) return null

  return (
    <div className="flex shrink-0 items-center gap-1.5 empty:hidden md:w-46 md:flex-col md:items-stretch md:gap-px md:pt-2 md:pb-2.5">
      {canDebug && (
        <DebugAction
          popoverSide={isAtLeastMd ? 'top' : 'bottom'}
          popoverAlign={isAtLeastMd ? 'start' : 'end'}
        />
      )}
      {canSetPolicy && <PluginPolicyAction isAtLeastMd={isAtLeastMd} />}
    </div>
  )
}

function PluginPolicyAction({ isAtLeastMd }: { isAtLeastMd: boolean }) {
  const { t } = useTranslation(['plugin'])
  const { data: policy } = useQuery(
    consoleQuery.workspaces.current.plugin.permission.fetch.get.queryOptions(),
  )
  const { mutate: changePolicy, isPending } = useMutation(
    consoleQuery.workspaces.current.plugin.permission.change.post.mutationOptions(),
  )
  if (!policy) return null

  // Saves are not optimistic: each one builds on the value the previous save wrote, so the
  // controls wait while one is pending.
  const handleChange = (key: PermissionSettingKey, value: PermissionType) => {
    if (!isPending) changePolicy({ body: { ...policy, [key]: value } })
  }
  const permissionsLabel = t(($) => $['privilege.permissions'], { ns: 'plugin' })

  return (
    <Popover>
      <PopoverTrigger
        render={
          <Button variant="ghost" className={utilityActionTriggerClassName}>
            <span
              aria-hidden="true"
              className="flex shrink-0 items-center justify-center md:size-5"
            >
              <span className="i-ri-equalizer-2-line size-4" />
            </span>
            <span className="max-md:sr-only md:min-w-0 md:truncate" title={permissionsLabel}>
              {permissionsLabel}
            </span>
          </Button>
        }
      />
      <PopoverContent
        side={isAtLeastMd ? 'top' : 'bottom'}
        align={isAtLeastMd ? 'start' : 'end'}
        sideOffset={4}
        className="border-0 bg-transparent p-0 shadow-none"
      >
        <PermissionQuickPanel permission={policy} disabled={isPending} onChange={handleChange} />
      </PopoverContent>
    </Popover>
  )
}
