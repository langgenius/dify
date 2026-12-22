import type { QueryClient } from '@tanstack/react-query'
import type { Locale } from '@/i18n/locale'
import type { PrefetchQuery } from '@/service/prefetch-query'
import { noop } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'
import { prefetchQuery } from '@/service/prefetch-query'

const HOME_RECENT_APPS_LIMIT = 8

export function homeExploreAppsQueryOptions(locale: Locale) {
  return consoleQuery.explore.apps.get.queryOptions({
    input: { query: { language: locale } },
  })
}

export function homeRecentAppsQueryOptions() {
  return consoleQuery.apps.recent.get.queryOptions({
    input: { query: { limit: HOME_RECENT_APPS_LIMIT } },
  })
}

export function homeExploreBannersQueryOptions(locale: Locale) {
  return consoleQuery.explore.banners.get.queryOptions({
    input: { query: { language: locale } },
  })
}

type HomeRouteOptions = { locale: Locale; enableExploreBanner: boolean }

export function getHomeRouteQueries({
  locale,
  enableExploreBanner,
}: HomeRouteOptions): PrefetchQuery[] {
  return [
    homeExploreAppsQueryOptions(locale),
    homeRecentAppsQueryOptions(),
    ...(enableExploreBanner ? [homeExploreBannersQueryOptions(locale)] : []),
  ]
}

export function prefetchHomeRouteQueries(queryClient: QueryClient, options: HomeRouteOptions) {
  for (const query of getHomeRouteQueries(options))
    void prefetchQuery(queryClient, query, { meta: { errorToast: false } }).catch(noop)
}
