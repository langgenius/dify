import type { Dependency, PluginDeclaration, PluginManifestInMarket } from '../../types'
import { useEffect, useState } from 'react'
import { usePluginAccess } from '@/app/components/plugins/plugin-access'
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

export const useInstallFromMarketplaceQuery = () => {
  const { canInstall, isInstallError, isInstallPending, retryInstall } = usePluginAccess()
  const [{ packageId, bundleInfo }, setInstallState] = usePluginInstallation()
  const [marketplaceInstall, setMarketplaceInstall] = useState<MarketplaceInstall | null>(null)
  const [dependencies, setDependencies] = useState<Dependency[]>([])
  const [isShowInstallFromMarketplace, setIsShowInstallFromMarketplace] = useState(false)
  // Retrying clears the error, which stays on screen until there is an answer.
  const [hasAccessFailed, setHasAccessFailed] = useState(isInstallError)
  if (isInstallError !== hasAccessFailed && !isInstallPending) setHasAccessFailed(isInstallError)

  useEffect(() => {
    if (!packageId && !bundleInfo) return

    // Not a refusal: the link stays until the answer is known.
    if (isInstallPending || isInstallError) return

    if (!canInstall) {
      setInstallState(null)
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

    loadMarketplaceInstall()

    return () => {
      ignore = true
    }
  }, [bundleInfo, canInstall, isInstallError, isInstallPending, packageId, setInstallState])

  const hideInstallFromMarketplace = () => {
    setMarketplaceInstall(null)
    setDependencies([])
    setIsShowInstallFromMarketplace(false)
    setInstallState(null)
  }

  return {
    accessFailed: hasAccessFailed && Boolean(packageId || bundleInfo),
    bundleInfo,
    dependencies,
    hideInstallFromMarketplace,
    isRetryingAccess: hasAccessFailed && isInstallPending,
    isShowInstallFromMarketplace,
    marketplaceInstall: marketplaceInstall?.packageId === packageId ? marketplaceInstall : null,
    retryAccess: retryInstall,
  }
}
