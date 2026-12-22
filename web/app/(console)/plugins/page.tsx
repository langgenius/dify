import type { LegacyPluginsSearchParams } from '@/app/components/plugins/plugin-routes'
import {
  getFirstPackageIdFromSearchParams,
  getInstallRedirectPathByPluginCategory,
  getInstallRedirectPathFromSearchParams,
  getLegacyPluginRedirectPath,
  parseMarketplacePluginId,
  shouldResolveInstallCategoryRedirect,
} from '@/app/components/plugins/plugin-routes'
import {
  fetchMarketplacePluginByIdentifier,
  fetchMarketplacePluginDetail,
} from '@/features/marketplace/lookups'
import { redirect } from '@/next/navigation'

type PluginListProps = {
  searchParams?: Promise<LegacyPluginsSearchParams>
}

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

const PluginList = async ({ searchParams }: PluginListProps) => {
  const resolvedSearchParams = (await searchParams) ?? {}
  const installRedirectPathFromSearchParams =
    getInstallRedirectPathFromSearchParams(resolvedSearchParams)

  if (installRedirectPathFromSearchParams) redirect(installRedirectPathFromSearchParams)

  if (shouldResolveInstallCategoryRedirect(resolvedSearchParams)) {
    const packageId = getFirstPackageIdFromSearchParams(resolvedSearchParams)
    const category = packageId ? await fetchPluginCategoryFromMarketplace(packageId) : undefined
    const installRedirectPath = getInstallRedirectPathByPluginCategory(
      category,
      resolvedSearchParams,
    )

    if (installRedirectPath) redirect(installRedirectPath)
  }

  const redirectPath = getLegacyPluginRedirectPath(resolvedSearchParams)

  redirect(redirectPath)
}

export default PluginList
