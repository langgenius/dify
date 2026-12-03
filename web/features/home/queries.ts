import type { QueryClient } from '@tanstack/react-query'
import type { Locale } from '@/i18n/locale'
import { noop } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'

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

export function prefetchHomeRouteQueries(
  queryClient: QueryClient,
  { locale, enableExploreBanner }: { locale: Locale; enableExploreBanner: boolean },
) {
  void queryClient
    .query({ ...homeExploreAppsQueryOptions(locale), meta: { errorToast: false } })
    .catch(noop)
  void queryClient
    .query({ ...homeRecentAppsQueryOptions(), meta: { errorToast: false } })
    .catch(noop)
  if (enableExploreBanner) {
    void queryClient
      .query({ ...homeExploreBannersQueryOptions(locale), meta: { errorToast: false } })
      .catch(noop)
  }
}
