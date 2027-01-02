import { queryOptions, useSuspenseQuery } from '@tanstack/react-query'
import { Suspense, useDeferredValue } from 'react'
import { useParams, useSearchParams } from 'react-router'
import { useLocale } from '#i18n'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { loadCreatorProfile } from '@/app/components/plugins/marketplace/creator-profile/data.server'
import DifyCreatorProfile from '@/app/components/plugins/marketplace/creator-profile/dify-profile'
import { MarketplaceInstallPermissionContext } from '@/app/components/plugins/marketplace/install-permission'
import { usePluginAccess } from '@/app/components/plugins/plugin-access'
import { ParamBoundary } from '../../helpers'
import { ConsoleNotFound } from '../not-found'

const creatorProfileQueryOptions = (request: Parameters<typeof loadCreatorProfile>[0]) =>
  queryOptions({
    queryKey: ['marketplace-creator-profile', request],
    queryFn: () => loadCreatorProfile(request),
  })

function CreatorProfile() {
  const { uniqueHandle = '' } = useParams<{ uniqueHandle: string }>()
  const [currentSearchParams] = useSearchParams()
  // Keeps the current profile on screen while the next sort order loads.
  const searchParams = useDeferredValue(currentSearchParams)
  const locale = useLocale()
  const { canInstall } = usePluginAccess()
  const { data: loadedProfile } = useSuspenseQuery(
    creatorProfileQueryOptions({
      uniqueHandle,
      publisherType: searchParams.get('publisher_type') ?? undefined,
      locale,
      sortBy: searchParams.get('sort_by') ?? undefined,
      sortOrder: searchParams.get('sort_order') ?? undefined,
    }),
  )

  if (!loadedProfile) return <ConsoleNotFound />

  return (
    <div
      id="marketplace-container"
      className="flex h-full min-h-0 flex-col overflow-y-auto bg-background-default"
    >
      <MarketplaceInstallPermissionContext value={canInstall}>
        <DifyCreatorProfile loadedProfile={loadedProfile} locale={locale} />
      </MarketplaceInstallPermissionContext>
    </div>
  )
}

export function Component() {
  return (
    <ParamBoundary>
      <Suspense fallback={<LoadingPlaceholder className="h-full min-h-40 flex-1" />}>
        <CreatorProfile />
      </Suspense>
    </ParamBoundary>
  )
}
