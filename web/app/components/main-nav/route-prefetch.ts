import type { QueryClient } from '@tanstack/react-query'
import type { Locale } from '@/i18n/locale'
import type { PrefetchQuery } from '@/service/prefetch-query'
import { getStudioRouteQueries } from '@/app/components/apps/queries'
import {
  datasetListInfiniteOptions,
  parseDatasetsRouteQuery,
} from '@/app/components/datasets/list/queries'
import {
  parsePublishedAppsUrlQuery,
  publishedAppsInfiniteOptions,
} from '@/app/components/explore/published-apps/queries'
import { getRosterRouteQueries } from '@/features/agent-v2/roster/queries'
import { getHomeRouteQueries } from '@/features/home/queries'
import { parseSkillsRouteQuery, skillsListInfiniteOptions } from '@/features/skills/list/queries'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'

type RouteContext = { queryClient: QueryClient; locale: Locale }

const ROUTE_QUERIES: Record<
  string,
  (searchParams: URLSearchParams, context: RouteContext) => PrefetchQuery[]
> = {
  '/': (_, { queryClient, locale }) =>
    getHomeRouteQueries({
      locale,
      enableExploreBanner:
        queryClient.getQueryData(systemFeaturesQueryOptions().queryKey)?.enable_explore_banner ??
        false,
    }),
  '/apps': getStudioRouteQueries,
  '/datasets': (searchParams) => [
    datasetListInfiniteOptions(parseDatasetsRouteQuery(searchParams)),
  ],
  '/agents': getRosterRouteQueries,
  '/skills': (searchParams) => [skillsListInfiniteOptions(parseSkillsRouteQuery(searchParams))],
  '/published-apps': (searchParams) => {
    const { category, sort_by: sortBy } = parsePublishedAppsUrlQuery(searchParams)
    return [publishedAppsInfiniteOptions({ category, sortBy })]
  },
}

/** What the page behind a navigation link shows first. Empty for the open page and other links. */
export function getLinkQueries(
  href: string,
  currentPathname: string,
  context: RouteContext,
): PrefetchQuery[] {
  if (!href.startsWith('/') || href.startsWith('//')) return []
  const { pathname, searchParams } = new URL(href, 'http://localhost')
  if (pathname === currentPathname) return []
  return ROUTE_QUERIES[pathname]?.(searchParams, context) ?? []
}
