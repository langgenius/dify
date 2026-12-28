import { useQueries, useQuery } from '@tanstack/react-query'
import { Suspense, useState } from 'react'
import { useLocale } from '#i18n'
import { learnDifyQueryOptions } from '@/app/components/explore/learn-dify/queries'
import { learnDifyHiddenStorage } from '@/app/components/explore/learn-dify/storage'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { useStorageValue } from '@/utils/storage'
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
  const isLearnDifyHidden = useStorageValue(learnDifyHiddenStorage)
  const showLearnDify = !isLearnDifyHidden && (systemFeatures?.enable_learn_app ?? false)
  const { isContentPending, recentAppCount } = useQueries({
    queries: [homeExploreAppsQueryOptions(locale), homeRecentAppsQueryOptions()],
    combine: ([exploreApps, recentApps]) => ({
      isContentPending: exploreApps.isPending || recentApps.isPending,
      recentAppCount: recentApps.data?.data.length,
    }),
  })
  const [cachedRecentAppCount] = useState(recentAppCount)
  const { isPending: isBannerPending } = useQuery({
    ...homeExploreBannersQueryOptions(locale),
    enabled: enableExploreBanner,
  })
  // Starts with the other requests. The section keeps its own place, so the page does not wait for it.
  useQuery({ ...learnDifyQueryOptions(locale), enabled: showLearnDify })

  const isPending =
    isSystemFeaturesPending || isContentPending || (enableExploreBanner && isBannerPending)
  const [hasShownContent, setHasShownContent] = useState(false)
  if (!isPending && !hasShownContent) setHasShownContent(true)

  const skeleton = (
    <HomeShell>
      <div className="flex flex-1 flex-col overflow-y-auto">
        <HomeSkeleton
          recentAppCount={hasShownContent ? recentAppCount : cachedRecentAppCount}
          showBanner={enableExploreBanner}
          showLearnDify={showLearnDify}
        />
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
