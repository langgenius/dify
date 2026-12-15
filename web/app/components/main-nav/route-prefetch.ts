import type { QueryClient } from '@tanstack/react-query'
import type { IntentInfinitePrefetcher, IntentPrefetcher } from '@/hooks/use-prefetch-on-intent'
import type { Locale } from '@/i18n/locale'
import {
  appsListInfiniteOptions,
  appsStarredQueryOptions,
  buildAppListQueryInput,
  parseAppsListUrlQuery,
} from '@/app/components/apps/queries'
import {
  datasetListInfiniteOptions,
  parseDatasetsRouteQuery,
} from '@/app/components/datasets/list/queries'
import {
  parsePublishedAppsUrlQuery,
  publishedAppsInfiniteOptions,
} from '@/app/components/explore/published-apps/queries'
import {
  difyRosterInfiniteOptions,
  parseDifyRosterUrlQuery,
} from '@/features/agent-v2/roster/queries'
import {
  homeExploreAppsQueryOptions,
  homeExploreBannersQueryOptions,
  homeRecentAppsQueryOptions,
} from '@/features/home/queries'
import { parseSkillsRouteQuery, skillsListInfiniteOptions } from '@/features/skills/list/queries'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'

const PREFETCHABLE_STATIC_ROUTES = new Set([
  '/',
  '/apps',
  '/datasets',
  '/agents',
  '/skills',
  '/published-apps',
])

function parseInternalHref(
  href: string,
): { pathname: string; searchParams: URLSearchParams } | null {
  if (!href.startsWith('/') || href.startsWith('//')) return null

  try {
    const url = new URL(href, 'http://localhost')
    return { pathname: url.pathname, searchParams: url.searchParams }
  } catch {
    return null
  }
}

export function canPrefetchStaticRoute(href: string, currentPathname?: string): boolean {
  const parsed = parseInternalHref(href)
  if (!parsed) return false
  if (currentPathname && parsed.pathname === currentPathname) return false
  return PREFETCHABLE_STATIC_ROUTES.has(parsed.pathname)
}

export function prefetchStaticRouteQueries({
  queryClient,
  href,
  currentPathname,
  locale,
  prefetch,
  prefetchInfinite,
}: {
  queryClient: QueryClient
  href: string
  currentPathname?: string
  locale: Locale
  prefetch: IntentPrefetcher
  prefetchInfinite: IntentInfinitePrefetcher
}): void {
  const parsed = parseInternalHref(href)
  if (!parsed) return
  if (currentPathname && parsed.pathname === currentPathname) return

  switch (parsed.pathname) {
    case '/': {
      const enableExploreBanner =
        queryClient.getQueryData(systemFeaturesQueryOptions().queryKey)?.enable_explore_banner ??
        false
      prefetch(homeExploreAppsQueryOptions(locale))
      prefetch(homeRecentAppsQueryOptions())
      if (enableExploreBanner) prefetch(homeExploreBannersQueryOptions(locale))
      return
    }
    case '/apps': {
      const appListQuery = buildAppListQueryInput(parseAppsListUrlQuery(parsed.searchParams))
      prefetchInfinite(appsListInfiniteOptions(appListQuery))
      prefetch(appsStarredQueryOptions(appListQuery))
      return
    }
    case '/datasets': {
      prefetchInfinite(datasetListInfiniteOptions(parseDatasetsRouteQuery(parsed.searchParams)))
      return
    }
    case '/agents': {
      prefetchInfinite(difyRosterInfiniteOptions(parseDifyRosterUrlQuery(parsed.searchParams)))
      return
    }
    case '/skills': {
      prefetchInfinite(skillsListInfiniteOptions(parseSkillsRouteQuery(parsed.searchParams)))
      return
    }
    case '/published-apps': {
      const { category, sort_by: sortBy } = parsePublishedAppsUrlQuery(parsed.searchParams)
      prefetchInfinite(publishedAppsInfiniteOptions({ category, sortBy }))
      break
    }
    default:
      break
  }
}
