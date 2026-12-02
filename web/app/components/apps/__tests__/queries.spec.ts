import { zAppPagination } from '@dify/contracts/api/console/apps/zod.gen'
import { QueryClient } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vite-plus/test'
import { consoleQuery } from '@/service/console'
import {
  APPS_LIST_PAGE_LIMIT,
  APPS_STARRED_LIMIT,
  appsListInfiniteOptions,
  appsStarredQueryOptions,
  buildAppListQueryInput,
  parseAppsListUrlQuery,
  prefetchAppsRouteQueries,
} from '../queries'

describe('studio apps route queries', () => {
  describe('parseAppsListUrlQuery', () => {
    it('returns default values when search params are omitted or empty', () => {
      const defaults = {
        category: 'all',
        creatorIDs: [],
        tagIDs: [],
        sort_by: 'last_modified',
        keywords: '',
      }

      expect(parseAppsListUrlQuery()).toEqual(defaults)
      expect(parseAppsListUrlQuery('')).toEqual(defaults)
      expect(parseAppsListUrlQuery(new URLSearchParams())).toEqual(defaults)
    })

    it('parses valid filters from strings, paths, URLs, and URLSearchParams', () => {
      const expected = {
        category: 'workflow',
        creatorIDs: ['creator-1', 'creator-2'],
        tagIDs: ['tag-1', 'tag-2'],
        sort_by: 'earliest_created',
        keywords: 'sales',
      }
      const query =
        'category=workflow&creatorIDs=creator-1;creator-2&tagIDs=tag-1;tag-2&sort_by=earliest_created&keywords=sales'

      expect(parseAppsListUrlQuery(`?${query}`)).toEqual(expected)
      expect(parseAppsListUrlQuery(query)).toEqual(expected)
      expect(parseAppsListUrlQuery(`/apps?${query}`)).toEqual(expected)
      expect(parseAppsListUrlQuery(`https://example.com/apps?${query}`)).toEqual(expected)
      expect(parseAppsListUrlQuery(new URLSearchParams(query))).toEqual(expected)
    })

    it('falls back to defaults for invalid category and sort_by values', () => {
      expect(parseAppsListUrlQuery('?category=channel&sort_by=invalid')).toEqual({
        category: 'all',
        creatorIDs: [],
        tagIDs: [],
        sort_by: 'last_modified',
        keywords: '',
      })
    })
  })

  describe('buildAppListQueryInput', () => {
    it('omits optional filters when defaults are active', () => {
      expect(buildAppListQueryInput(parseAppsListUrlQuery())).toEqual({
        page: 1,
        limit: APPS_LIST_PAGE_LIMIT,
        name: '',
        sort_by: 'last_modified',
      })
    })

    it('includes mode, tag_ids, and creator_ids when filters are active', () => {
      expect(
        buildAppListQueryInput({
          category: 'workflow',
          creatorIDs: ['creator-1'],
          keywords: 'sales',
          sort_by: 'earliest_created',
          tagIDs: ['tag-1'],
        }),
      ).toEqual({
        page: 1,
        limit: APPS_LIST_PAGE_LIMIT,
        name: 'sales',
        sort_by: 'earliest_created',
        tag_ids: ['tag-1'],
        creator_ids: ['creator-1'],
        mode: 'workflow',
      })
    })
  })

  describe('query options parity and pagination', () => {
    it('produces identical keys for apps.get infinite options regardless of refetchInterval', () => {
      const appListQuery = buildAppListQueryInput(
        parseAppsListUrlQuery('?category=workflow&keywords=sales&tagIDs=tag-1'),
      )
      const baseOptions = appsListInfiniteOptions(appListQuery)
      const pollingOptions = appsListInfiniteOptions(appListQuery, { refetchInterval: 10000 })
      const directOptions = consoleQuery.apps.get.infiniteOptions({
        input: (pageParam) => ({
          query: {
            ...appListQuery,
            page: Number(pageParam),
          },
        }),
        getNextPageParam: (lastPage) => (lastPage.has_more ? lastPage.page + 1 : undefined),
        initialPageParam: 1,
      })

      expect(baseOptions.queryKey).toEqual(directOptions.queryKey)
      expect(pollingOptions.queryKey).toEqual(baseOptions.queryKey)
      expect(pollingOptions.refetchInterval).toBe(10000)

      const page1 = zAppPagination.parse({
        data: [],
        page: 1,
        limit: APPS_LIST_PAGE_LIMIT,
        has_more: true,
        total: 40,
      })
      const page2 = zAppPagination.parse({
        data: [],
        page: 2,
        limit: APPS_LIST_PAGE_LIMIT,
        has_more: false,
        total: 40,
      })
      expect(baseOptions.getNextPageParam(page1)).toBe(2)
      expect(baseOptions.getNextPageParam(page2)).toBeUndefined()
    })

    it('matches consoleQuery.apps.starred.get key with page 1 and limit 100', () => {
      const appListQuery = buildAppListQueryInput(
        parseAppsListUrlQuery('?creatorIDs=creator-1&sort_by=recently_created'),
      )

      expect(appsStarredQueryOptions(appListQuery).queryKey).toEqual(
        consoleQuery.apps.starred.get.queryKey({
          input: {
            query: {
              ...appListQuery,
              page: 1,
              limit: APPS_STARRED_LIMIT,
            },
          },
        }),
      )
    })
  })

  describe('prefetchAppsRouteQueries', () => {
    it('prefetches apps.get and apps.starred.get in parallel using parsed search params', () => {
      const queryClient = new QueryClient()
      const infiniteSpy = vi
        .spyOn(queryClient, 'infiniteQuery')
        .mockResolvedValue(undefined as never)
      const querySpy = vi.spyOn(queryClient, 'query').mockResolvedValue(undefined as never)

      const search = '?category=chat&creatorIDs=creator-1&tagIDs=tag-1&keywords=help'
      const expectedQuery = buildAppListQueryInput(parseAppsListUrlQuery(search))

      prefetchAppsRouteQueries(queryClient, search)

      expect(infiniteSpy).toHaveBeenCalledTimes(1)
      expect(querySpy).toHaveBeenCalledTimes(1)
      expect(infiniteSpy.mock.calls[0]?.[0].queryKey).toEqual(
        appsListInfiniteOptions(expectedQuery).queryKey,
      )
      expect(querySpy.mock.calls[0]?.[0].queryKey).toEqual(
        appsStarredQueryOptions(expectedQuery).queryKey,
      )
    })

    it('uses default query input when search params are omitted and swallows rejections', async () => {
      const queryClient = new QueryClient()
      const infiniteSpy = vi
        .spyOn(queryClient, 'infiniteQuery')
        .mockRejectedValue(new Error('apps failed'))
      const querySpy = vi.spyOn(queryClient, 'query').mockRejectedValue(new Error('starred failed'))

      const defaultQuery = buildAppListQueryInput(parseAppsListUrlQuery())

      expect(() => prefetchAppsRouteQueries(queryClient)).not.toThrow()
      expect(infiniteSpy.mock.calls[0]?.[0].queryKey).toEqual(
        appsListInfiniteOptions(defaultQuery).queryKey,
      )
      expect(querySpy.mock.calls[0]?.[0].queryKey).toEqual(
        appsStarredQueryOptions(defaultQuery).queryKey,
      )

      await Promise.resolve()
    })
  })
})
