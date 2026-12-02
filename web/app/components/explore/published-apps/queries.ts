import type { QueryClient } from '@tanstack/react-query'
import type { inferParserType } from 'nuqs/server'
import type { AppListUrlQuery } from '@/app/components/apps/query-params'
import { noop } from '@tanstack/react-query'
import { createLoader, parseAsStringLiteral } from 'nuqs/server'
import { appListQueryParsers } from '@/app/components/apps/query-params'
import { consoleQuery } from '@/service/console'

const PUBLISHED_APPS_PAGE_LIMIT = 100

const publishedAppSortParser = parseAsStringLiteral<AppListUrlQuery['sort_by']>([
  'recently_created',
  'earliest_created',
]).withDefault('recently_created')

export const publishedAppsQueryParsers = {
  view: parseAsStringLiteral(['all', 'starred']).withDefault('all'),
  category: appListQueryParsers.category,
  sort_by: publishedAppSortParser,
}

export type PublishedAppsUrlQuery = inferParserType<typeof publishedAppsQueryParsers>

const loadPublishedAppsUrlQuery = createLoader(publishedAppsQueryParsers)

function toURLSearchParams(searchParams?: URLSearchParams | string): URLSearchParams {
  if (!searchParams) return new URLSearchParams()
  if (searchParams instanceof URLSearchParams) return searchParams
  if (searchParams.startsWith('/') || /^[a-z][a-z0-9+.-]*:/i.test(searchParams)) {
    try {
      return new URL(searchParams, 'http://localhost').searchParams
    } catch {
      return new URLSearchParams()
    }
  }
  return new URLSearchParams(searchParams)
}

export function parsePublishedAppsUrlQuery(
  searchParams: URLSearchParams | string = '',
): PublishedAppsUrlQuery {
  return loadPublishedAppsUrlQuery(toURLSearchParams(searchParams))
}

export function publishedAppsInfiniteOptions({
  category,
  sortBy,
}: {
  category: PublishedAppsUrlQuery['category']
  sortBy: PublishedAppsUrlQuery['sort_by']
}) {
  return consoleQuery.installedApps.get.infiniteOptions({
    input: (cursor: string | undefined) => ({
      query: { limit: PUBLISHED_APPS_PAGE_LIMIT, cursor, mode: category, sort_by: sortBy },
    }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (page, _pages, cursor, cursors) => {
      const next = page.has_more ? page.next_cursor : null
      return next && next !== cursor && !cursors.includes(next) ? next : undefined
    },
  })
}

export function prefetchPublishedAppsRouteQueries(
  queryClient: QueryClient,
  searchParams?: URLSearchParams | string,
) {
  const { category, sort_by: sortBy } = parsePublishedAppsUrlQuery(searchParams)
  void queryClient
    .infiniteQuery({
      ...publishedAppsInfiniteOptions({ category, sortBy }),
      meta: { errorToast: false },
    })
    .catch(noop)
}
