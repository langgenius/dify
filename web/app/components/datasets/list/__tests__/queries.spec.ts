import { createConsoleQueryClient } from '@/test/console/query-data'
import {
  datasetListInfiniteOptions,
  knowledgeSpacesListInfiniteOptions,
  prefetchDatasetsRouteQueries,
} from '../queries'

const listDatasets = vi.hoisted(() => vi.fn())
const listKnowledgeSpaces = vi.hoisted(() => vi.fn())

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'datasets.get': listDatasets,
      'knowledgeFs.spaces.get': listKnowledgeSpaces,
    }),
  }
})

describe('datasets list queries', () => {
  beforeEach(() => {
    listDatasets.mockReset().mockResolvedValue({
      data: [],
      has_more: false,
      limit: 30,
      page: 1,
      total: 0,
    })
    listKnowledgeSpaces.mockReset().mockResolvedValue({
      data: [],
      has_more: false,
      limit: 30,
      page: 1,
      total: 0,
    })
  })

  it('prefetches the classic dataset list with defaults and populates the shared query key', async () => {
    const queryClient = createConsoleQueryClient()

    await prefetchDatasetsRouteQueries(queryClient)

    expect(listDatasets).toHaveBeenCalledExactlyOnceWith({
      query: {
        include_all: false,
        limit: 30,
        page: 1,
      },
    })
    expect(listKnowledgeSpaces).not.toHaveBeenCalled()
    expect(
      queryClient.getQueryData(
        datasetListInfiniteOptions({
          creatorIds: [],
          includeAll: false,
          keyword: '',
          tagIds: [],
        }).queryKey,
      ),
    ).toEqual({
      pageParams: [1],
      pages: [{ data: [], has_more: false, limit: 30, page: 1, total: 0 }],
    })
  })

  it('parses and normalizes creator_ids from URLSearchParams and strings for classic view', async () => {
    const queryClient = createConsoleQueryClient()

    await prefetchDatasetsRouteQueries(queryClient, {
      searchParams: '?creator_ids=user-1;;user-2;user-1',
    })

    expect(listDatasets).toHaveBeenCalledExactlyOnceWith({
      query: {
        creator_ids: ['user-1', 'user-2'],
        include_all: false,
        limit: 30,
        page: 1,
      },
    })
    expect(
      queryClient.getQueryData(
        datasetListInfiniteOptions({
          creatorIds: ['user-1', 'user-2'],
          includeAll: false,
          keyword: '',
          tagIds: [],
        }).queryKey,
      ),
    ).toBeDefined()
  })

  it('falls back to classic dataset list when view=agent but enableKnowledgeFs is false', async () => {
    const queryClient = createConsoleQueryClient()

    await prefetchDatasetsRouteQueries(queryClient, {
      enableKnowledgeFs: false,
      searchParams: new URLSearchParams('view=agent&creator_ids=user-1'),
    })

    expect(listDatasets).toHaveBeenCalledExactlyOnceWith({
      query: {
        creator_ids: ['user-1'],
        include_all: false,
        limit: 30,
        page: 1,
      },
    })
    expect(listKnowledgeSpaces).not.toHaveBeenCalled()
  })

  it('prefetches knowledge spaces when enableKnowledgeFs is true and view=agent', async () => {
    const queryClient = createConsoleQueryClient()

    await prefetchDatasetsRouteQueries(queryClient, {
      enableKnowledgeFs: true,
      searchParams: new URLSearchParams(
        'view=agent&creator_ids=user-1&tag_ids=tag-1;tag-2&query=%20docs%20',
      ),
    })

    expect(listDatasets).not.toHaveBeenCalled()
    expect(listKnowledgeSpaces).toHaveBeenCalledExactlyOnceWith({
      query: {
        creator_ids: ['user-1'],
        limit: 30,
        page: 1,
        query: 'docs',
        tag_ids: ['tag-1', 'tag-2'],
      },
    })
    expect(
      queryClient.getQueryData(
        knowledgeSpacesListInfiniteOptions({
          creatorIds: ['user-1'],
          query: 'docs',
          tagIds: ['tag-1', 'tag-2'],
        }).queryKey,
      ),
    ).toEqual({
      pageParams: [1],
      pages: [{ data: [], has_more: false, limit: 30, page: 1, total: 0 }],
    })
  })

  it('swallows prefetch errors without rejecting', async () => {
    const queryClient = createConsoleQueryClient()
    listDatasets.mockRejectedValueOnce(new Error('network error'))

    await expect(prefetchDatasetsRouteQueries(queryClient)).resolves.toBeUndefined()
  })
})
