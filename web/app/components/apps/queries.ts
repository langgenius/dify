import type { GetAppsData } from '@dify/contracts/api/console/apps/types.gen'
import type { QueryClient } from '@tanstack/react-query'
import type { AppListUrlQuery } from './query-params'
import { keepPreviousData, noop } from '@tanstack/react-query'
import { createLoader } from 'nuqs/server'
import { consoleQuery } from '@/service/console'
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
  sort_by: sortBy,
  tagIDs,
}: Pick<
  AppListUrlQuery,
  'category' | 'creatorIDs' | 'keywords' | 'sort_by' | 'tagIDs'
>): AppListQuery {
  return {
    page: 1,
    limit: APPS_LIST_PAGE_LIMIT,
    name: keywords,
    sort_by: sortBy,
    ...(tagIDs.length ? { tag_ids: tagIDs } : {}),
    ...(creatorIDs.length ? { creator_ids: creatorIDs } : {}),
    ...(category !== 'all' ? { mode: category } : {}),
  }
}

export function appsListInfiniteOptions(
  appListQuery: AppListQuery,
  options?: { refetchInterval?: number | false },
) {
  return consoleQuery.apps.get.infiniteOptions({
    input: (pageParam) => ({
      query: {
        ...appListQuery,
        page: Number(pageParam),
      },
    }),
    getNextPageParam: (lastPage) => (lastPage.has_more ? lastPage.page + 1 : undefined),
    initialPageParam: 1,
    placeholderData: keepPreviousData,
    ...(options?.refetchInterval !== undefined ? { refetchInterval: options.refetchInterval } : {}),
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

export function prefetchAppsRouteQueries(
  queryClient: QueryClient,
  searchParams?: URLSearchParams | string,
) {
  const appListQuery = buildAppListQueryInput(parseAppsListUrlQuery(searchParams))
  void queryClient
    .infiniteQuery({ ...appsListInfiniteOptions(appListQuery), meta: { errorToast: false } })
    .catch(noop)
  void queryClient
    .query({ ...appsStarredQueryOptions(appListQuery), meta: { errorToast: false } })
    .catch(noop)
}
