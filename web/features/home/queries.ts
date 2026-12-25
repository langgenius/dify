import type { Locale } from '@/i18n/locale'
import { consoleQuery } from '@/service/console'

export const HOME_RECENT_APPS_LIMIT = 8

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
