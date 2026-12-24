import type { LegacyPluginsSearchParams } from '@/app/components/plugins/plugin-routes'
import { queryOptions, useSuspenseQuery } from '@tanstack/react-query'
import { Navigate, useSearchParams } from 'react-router'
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
import { searchParamsToRecord } from '@/utils/url-path'

const fetchPluginCategoryFromMarketplace = async (packageId: string) => {
  try {
    const pluginId = parseMarketplacePluginId(packageId)
    const payload = pluginId
      ? await fetchMarketplacePluginDetail(pluginId)
      : await fetchMarketplacePluginByIdentifier(packageId)

    return payload.data?.plugin?.category ?? null
  } catch {
    return null
  }
}

const installCategoryQueryOptions = (packageId: string | null) =>
  queryOptions({
    queryKey: ['legacy-plugin-install-category', packageId],
    queryFn: () => (packageId ? fetchPluginCategoryFromMarketplace(packageId) : null),
  })

function InstallCategoryRedirect({ searchParams }: { searchParams: LegacyPluginsSearchParams }) {
  const packageId = getFirstPackageIdFromSearchParams(searchParams)
  const { data: category } = useSuspenseQuery(installCategoryQueryOptions(packageId))

  return (
    <Navigate
      to={
        getInstallRedirectPathByPluginCategory(category ?? undefined, searchParams) ??
        getLegacyPluginRedirectPath(searchParams)
      }
      replace
    />
  )
}

export default function PluginList() {
  const [currentSearchParams] = useSearchParams()
  const searchParams = searchParamsToRecord(currentSearchParams)
  const installRedirectPath = getInstallRedirectPathFromSearchParams(searchParams)

  if (installRedirectPath) return <Navigate to={installRedirectPath} replace />

  if (shouldResolveInstallCategoryRedirect(searchParams))
    return <InstallCategoryRedirect searchParams={searchParams} />

  return <Navigate to={getLegacyPluginRedirectPath(searchParams)} replace />
}
