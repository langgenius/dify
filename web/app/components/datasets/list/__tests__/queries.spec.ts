// @vitest-environment node

import { consoleQuery } from '@/service/console'
import { datasetListInfiniteOptions, parseDatasetsRouteQuery } from '../queries'

describe('datasets list queries', () => {
  it('builds default classic dataset list infinite options matching consoleQuery', () => {
    const options = datasetListInfiniteOptions(parseDatasetsRouteQuery())

    expect(options.queryKey).toEqual(
      consoleQuery.datasets.get.infiniteOptions({
        input: (pageParam) => ({
          query: {
            page: Number(pageParam),
            limit: 30,
            include_all: false,
          },
        }),
        getNextPageParam: (lastPage) => (lastPage.has_more ? lastPage.page + 1 : undefined),
        initialPageParam: 1,
      }).queryKey,
    )
    expect(options.initialPageParam).toBe(1)
  })

  it('parses creator_ids from URL search params identically to creatorIdsParser', () => {
    const parsed = parseDatasetsRouteQuery('creator_ids=u1;u2')
    expect(parsed).toEqual({
      creatorIds: ['u1', 'u2'],
      includeAll: false,
      keyword: '',
      tagIds: [],
    })

    const options = datasetListInfiniteOptions(parsed)
    expect(options.queryKey).toEqual(
      consoleQuery.datasets.get.infiniteOptions({
        input: (pageParam) => ({
          query: {
            page: Number(pageParam),
            limit: 30,
            include_all: false,
            creator_ids: ['u1', 'u2'],
          },
        }),
        getNextPageParam: (lastPage) => (lastPage.has_more ? lastPage.page + 1 : undefined),
        initialPageParam: 1,
      }).queryKey,
    )
  })
})
