import type { QueryClient } from '@tanstack/react-query'
import type { IntentInfinitePrefetcher, IntentPrefetcher } from '@/hooks/use-prefetch-on-intent'
import type { Locale } from '@/i18n/locale'
import { noop } from '@tanstack/react-query'
import {
  appsListInfiniteOptions,
  appsStarredQueryOptions,
  buildAppListQueryInput,
  parseAppsListUrlQuery,
} from '@/app/components/apps/queries'
import {
  datasetListInfiniteOptions,
  knowledgeViewParser,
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
      // The other view has a list of its own.
      if (knowledgeViewParser.parse(parsed.searchParams.get('view') ?? '') === 'agent') return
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

/**
 * Starts the queries of a page that is being opened, without waiting for them. The page's own
 * observers join these requests, so they retry like observers do, and failures stay silent here.
 */
export async function startPageQueries({
  queryClient,
  href,
  locale,
  retry,
}: {
  queryClient: QueryClient
  href: string
  locale: Locale
  retry: (failureCount: number, error: unknown) => boolean
}) {
  const prefetch: IntentPrefetcher = (options) =>
    void queryClient
      .query({ ...options, retry, meta: { ...options.meta, errorToast: false } })
      .catch(noop)
  const prefetchInfinite: IntentInfinitePrefetcher = (options) =>
    void queryClient
      .infiniteQuery({ ...options, retry, meta: { ...options.meta, errorToast: false } })
      .catch(noop)

  prefetchStaticRouteQueries({ queryClient, href, locale, prefetch, prefetchInfinite })

  // On a first visit only the system features tell whether the home page has banners.
  if (parseInternalHref(href)?.pathname !== '/') return
  const systemFeatures = await queryClient
    .query({ ...systemFeaturesQueryOptions(), staleTime: 'static', retry })
    .catch(noop)
  if (systemFeatures?.enable_explore_banner) prefetch(homeExploreBannersQueryOptions(locale))
}
