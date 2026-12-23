import { useQueries, useQuery } from '@tanstack/react-query'
import { Suspense, useState } from 'react'
import { useLocale } from '#i18n'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { HomeContent } from './home-content/home-content'
import { HomeShell } from './home-shell'
import { HomeSkeleton } from './home-skeleton'
import {
  homeExploreAppsQueryOptions,
  homeExploreBannersQueryOptions,
  homeRecentAppsQueryOptions,
} from './queries'

export function HomePage() {
  const locale = useLocale()
  const { data: systemFeatures, isPending: isSystemFeaturesPending } = useQuery(
    systemFeaturesQueryOptions(),
  )
  const enableExploreBanner = systemFeatures?.enable_explore_banner ?? false
  const isContentPending = useQueries({
    queries: [homeExploreAppsQueryOptions(locale), homeRecentAppsQueryOptions()],
    combine: (queries) => queries.some(({ isPending }) => isPending),
  })
  const { isPending: isBannerPending } = useQuery({
    ...homeExploreBannersQueryOptions(locale),
    enabled: enableExploreBanner,
  })

  const isPending =
    isSystemFeaturesPending || isContentPending || (enableExploreBanner && isBannerPending)
  const [hasShownContent, setHasShownContent] = useState(false)
  if (!isPending && !hasShownContent) setHasShownContent(true)

  const skeleton = (
    <HomeShell>
      <div className="flex flex-1 flex-col overflow-y-auto">
        <HomeSkeleton showBanner={enableExploreBanner} />
      </div>
    </HomeShell>
  )

  // React keeps a Suspense fallback for at least 300ms, even when the data arrives right after it.
  // Later loads, such as for another language, suspend instead, which keeps the state of the
  // content, such as the search.
  if (isPending && !hasShownContent) return skeleton

  return (
    <Suspense fallback={skeleton}>
      <HomeContent />
    </Suspense>
  )
}
