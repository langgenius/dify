import { dehydrate, HydrationBoundary } from '@tanstack/react-query'
import { Suspense } from 'react'
import { getQueryClient } from '@/app/get-query-client'
import { getOptionalSystemFeatures } from '@/features/system-features/server'
import { getLocaleOnServer } from '@/i18n/server'
import { HomeContent } from './home-content/home-content'
import { HomeShell } from './home-shell'
import { HomeSkeleton } from './home-skeleton'
import { prefetchHomeRouteQueries } from './queries'

export async function HomePage() {
  const homeQueryClient = getQueryClient()
  const [locale, systemFeatures] = await Promise.all([
    getLocaleOnServer(),
    getOptionalSystemFeatures(),
  ])
  const enableExploreBanner = systemFeatures?.enable_explore_banner ?? false

  prefetchHomeRouteQueries(homeQueryClient, { locale, enableExploreBanner })

  const dehydratedState = dehydrate(homeQueryClient)

  return (
    <HydrationBoundary state={dehydratedState}>
      <Suspense
        fallback={
          <HomeShell>
            <div className="flex flex-1 flex-col overflow-y-auto">
              <HomeSkeleton showBanner={enableExploreBanner} />
            </div>
          </HomeShell>
        }
      >
        <HomeContent />
      </Suspense>
    </HydrationBoundary>
  )
}
