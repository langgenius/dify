import type { GetAppsData } from '@dify/contracts/api/console/apps/types.gen'
import type { AppListUrlQuery } from './query-params'
import type { PrefetchQuery } from '@/service/prefetch-query'
import { keepPreviousData } from '@tanstack/react-query'
import { createLoader } from 'nuqs/server'
import { consoleQuery } from '@/service/console'
import { supportsPublishStatusFilter } from './app-type'
import { appListQueryParsers } from './query-params'

export type AppListQuery = NonNullable<GetAppsData['query']>

export const APPS_LIST_PAGE_LIMIT = 30
export const APPS_STARRED_LIMIT = 100

const loadAppsListUrlQuery = createLoader(appListQueryParsers)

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

export function parseAppsListUrlQuery(
  searchParams: URLSearchParams | string = '',
): AppListUrlQuery {
  return loadAppsListUrlQuery(toURLSearchParams(searchParams))
}

export function buildAppListQueryInput({
  category,
  creatorIDs,
  keywords,
  published,
  sort_by: sortBy,
  tagIDs,
}: Pick<AppListUrlQuery, 'category' | 'creatorIDs' | 'keywords' | 'sort_by' | 'tagIDs'> & {
  published?: AppListUrlQuery['published']
}): AppListQuery {
  return {
    page: 1,
    limit: APPS_LIST_PAGE_LIMIT,
    name: keywords,
    sort_by: sortBy,
    ...(tagIDs.length ? { tag_ids: tagIDs } : {}),
    ...(creatorIDs.length ? { creator_ids: creatorIDs } : {}),
    ...(category !== 'all' ? { mode: category } : {}),
    ...(supportsPublishStatusFilter(category) && published === 'unpublished'
      ? { published: false }
      : {}),
  }
}

export function appsListInfiniteOptions(appListQuery: AppListQuery) {
  return consoleQuery.apps.get.infiniteOptions({
    input: (pageParam) => ({
      query: {
        ...appListQuery,
        page: Number(pageParam),
      },
    }),
    getNextPageParam: (lastPage) => (lastPage.has_more ? lastPage.page + 1 : undefined),
    initialPageParam: 1,
  })
}

export function appsStarredQueryOptions(appListQuery: AppListQuery) {
  return consoleQuery.apps.starred.get.queryOptions({
    input: {
      query: {
        ...appListQuery,
        page: 1,
        limit: APPS_STARRED_LIMIT,
      },
    },
    placeholderData: keepPreviousData,
  })
}

/** What the page shows first, for its route loader and for links to it. */
export function getStudioRouteQueries(searchParams: URLSearchParams): PrefetchQuery[] {
  const appListQuery = buildAppListQueryInput(parseAppsListUrlQuery(searchParams))
  return [appsListInfiniteOptions(appListQuery), appsStarredQueryOptions(appListQuery)]
}
