'use client'

import type { Dependency, PluginDeclaration, PluginManifestInMarket } from '../../types'
import { useEffect, useState } from 'react'
import { parseMarketplacePluginId } from '@/app/components/plugins/plugin-routes'
import { reportRequestError } from '@/app/query-error-toast'
import { getMarketplacePluginIconUrl } from '@/features/marketplace/api'
import {
  fetchMarketplaceBundleDetail,
  fetchMarketplacePluginByIdentifier,
  fetchMarketplacePluginDetail,
} from '@/features/marketplace/lookups'
import { usePluginInstallation } from '@/hooks/use-query-params'

type MarketplaceInstall = {
  manifest: PluginDeclaration | PluginManifestInMarket
  packageId: string
  uniqueIdentifier: string
}

async function resolveMarketplaceUniqueIdentifier(packageId: string) {
  const pluginId = parseMarketplacePluginId(packageId)
  if (!pluginId) return packageId

  const { data } = await fetchMarketplacePluginDetail(pluginId)
  return data.plugin.latest_package_identifier
}

export type UseInstallFromMarketplaceQueryOptions = {
  canInstallPlugin: boolean
  isPermissionLoading?: boolean
  onPackageCategoryResolved?: (category: string | undefined, packageId: string) => boolean
}

export const useInstallFromMarketplaceQuery = ({
  canInstallPlugin,
  isPermissionLoading = false,
  onPackageCategoryResolved,
}: UseInstallFromMarketplaceQueryOptions) => {
  const [{ packageId, bundleInfo }, setInstallState] = usePluginInstallation()
  const [marketplaceInstall, setMarketplaceInstall] = useState<MarketplaceInstall | null>(null)
  const [dependencies, setDependencies] = useState<Dependency[]>([])
  const [isShowInstallFromMarketplace, setIsShowInstallFromMarketplace] = useState(false)

  useEffect(() => {
    if (!packageId && !bundleInfo) return

    if (isPermissionLoading) return

    if (!canInstallPlugin) {
      void setInstallState(null)
      return
    }

    let ignore = false

    const loadMarketplaceInstall = async () => {
      if (packageId) {
        try {
          const uniqueIdentifier = await resolveMarketplaceUniqueIdentifier(packageId)
          const { data } = await fetchMarketplacePluginByIdentifier(uniqueIdentifier)
          if (ignore) return

          const { plugin, version } = data
          const redirected = onPackageCategoryResolved?.(plugin.category, packageId)
          if (redirected) return

          setMarketplaceInstall({
            packageId,
            uniqueIdentifier,
            manifest: {
              ...plugin,
              version: version.version,
              icon: getMarketplacePluginIconUrl(`${plugin.org}/${plugin.name}`),
            },
          })
          setIsShowInstallFromMarketplace(true)
        } catch (error) {
          // The deep link opens nothing when the lookup fails, so the failure is reported here.
          if (!ignore) reportRequestError(error)
        }
        return
      }

      if (bundleInfo) {
        try {
          const { data } = await fetchMarketplaceBundleDetail(bundleInfo)
          if (ignore) return

          setDependencies(data.version.dependencies)
          setIsShowInstallFromMarketplace(true)
        } catch (error) {
          if (!ignore) reportRequestError(error)
        }
      }
    }

    void loadMarketplaceInstall()

    return () => {
      ignore = true
    }
  }, [
    bundleInfo,
    canInstallPlugin,
    isPermissionLoading,
    onPackageCategoryResolved,
    packageId,
    setInstallState,
  ])

  const hideInstallFromMarketplace = () => {
    setMarketplaceInstall(null)
    setDependencies([])
    setIsShowInstallFromMarketplace(false)
    void setInstallState(null)
  }

  return {
    bundleInfo,
    dependencies,
    hideInstallFromMarketplace,
    isShowInstallFromMarketplace,
    marketplaceInstall: marketplaceInstall?.packageId === packageId ? marketplaceInstall : null,
  }
}
