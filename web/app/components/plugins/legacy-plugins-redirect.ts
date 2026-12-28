import {
  fetchMarketplacePluginByIdentifier,
  fetchMarketplacePluginDetail,
} from '@/features/marketplace/lookups'
import { searchParamsToRecord } from '@/utils/url-path'
import {
  getFirstPackageIdFromSearchParams,
  getInstallRedirectPathByPluginCategory,
  getInstallRedirectPathFromSearchParams,
  getLegacyPluginRedirectPath,
  parseMarketplacePluginId,
  shouldResolveInstallCategoryRedirect,
} from './plugin-routes'

const fetchPluginCategoryFromMarketplace = async (packageId: string) => {
  try {
    const pluginId = parseMarketplacePluginId(packageId)
    const payload = pluginId
      ? await fetchMarketplacePluginDetail(pluginId)
      : await fetchMarketplacePluginByIdentifier(packageId)

    return payload.data?.plugin?.category
  } catch {
    return undefined
  }
}

/** Where the former `/plugins` page leads. An install link opens the category of its plugin. */
export async function resolveLegacyPluginsRedirect(query: URLSearchParams) {
  const searchParams = searchParamsToRecord(query)
  const installRedirectPath = getInstallRedirectPathFromSearchParams(searchParams)
  if (installRedirectPath) return installRedirectPath

  const packageId = shouldResolveInstallCategoryRedirect(searchParams)
    ? getFirstPackageIdFromSearchParams(searchParams)
    : null
  const category = packageId ? await fetchPluginCategoryFromMarketplace(packageId) : undefined

  return (
    (packageId && getInstallRedirectPathByPluginCategory(category, searchParams)) ||
    getLegacyPluginRedirectPath(searchParams)
  )
}
