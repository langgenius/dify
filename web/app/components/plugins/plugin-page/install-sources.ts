import { useSuspenseQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useMarketplace } from '@/features/marketplace/client'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import { useOpenPluginPricing } from './use-open-plugin-pricing'

export function usePluginInstallAccess() {
  const { data: system } = useSuspenseQuery(systemFeaturesQueryOptions())
  const { data: workspace } = useSuspenseQuery(
    consoleQuery.features.get.queryOptions({
      select: (features) => ({
        github: features.plugin_github_install_enabled,
        local: features.plugin_local_package_install_enabled,
      }),
    }),
  )

  const marketplaceOnly = system.plugin_installation_permission.restrict_to_marketplace_only
  // An explicit system-wide denial takes precedence over both workspace entitlements.
  const packagesDisabled =
    'can_install_local_plugin_package' in system &&
    system.can_install_local_plugin_package === false
  const canInstallPackages = !marketplaceOnly && !packagesDisabled
  return {
    github: canInstallPackages && workspace.github,
    local: canInstallPackages && workspace.local,
    offerUpgrade: !marketplaceOnly && system.deployment_edition === 'CLOUD',
  }
}

type InstallSource = {
  action: 'marketplace' | 'github' | 'local'
  text: string
  requiresUpgrade: boolean
}

export function usePluginInstallSources() {
  const { t } = useTranslation(['plugin'])
  const marketplace = useMarketplace()
  const access = usePluginInstallAccess()
  const openPricing = useOpenPluginPricing()
  const sources: InstallSource[] = []
  if (marketplace)
    sources.push({
      action: 'marketplace',
      text: t(($) => $['source.marketplace'], { ns: 'plugin' }),
      requiresUpgrade: false,
    })
  if (access.github || access.offerUpgrade)
    sources.push({
      action: 'github',
      text: t(($) => $['source.github'], { ns: 'plugin' }),
      requiresUpgrade: !access.github,
    })
  if (access.local || access.offerUpgrade)
    sources.push({
      action: 'local',
      text: t(($) => $['source.local'], { ns: 'plugin' }),
      requiresUpgrade: !access.local,
    })

  return {
    sources,
    canInstallLocal: access.local,
    openPricing,
  }
}
