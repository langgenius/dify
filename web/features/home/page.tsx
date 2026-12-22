import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Suspense, useEffect } from 'react'
import { useLocale } from '#i18n'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { HomeContent } from './home-content/home-content'
import { HomeShell } from './home-shell'
import { HomeSkeleton } from './home-skeleton'
import { prefetchHomeRouteQueries } from './queries'

export function HomePage() {
  const queryClient = useQueryClient()
  const locale = useLocale()
  const { data: systemFeatures } = useQuery(systemFeaturesQueryOptions())
  const enableExploreBanner = systemFeatures?.enable_explore_banner ?? false

  useEffect(() => {
    prefetchHomeRouteQueries(queryClient, { locale, enableExploreBanner })
  }, [enableExploreBanner, locale, queryClient])

  return (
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
  )
}
