import { createConsoleQueryClient } from '@/test/console/query-data'
import { prefetchSkillsRouteQueries, skillsListInfiniteOptions } from '../queries'

const listSkills = vi.hoisted(() => vi.fn())

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.skills.get': listSkills,
    }),
  }
})

describe('skills list queries', () => {
  beforeEach(() => {
    listSkills.mockReset().mockResolvedValue({
      data: [],
      has_more: false,
      limit: 20,
      page: 1,
      total: 0,
    })
  })

  it('prefetches the unfiltered skills list and populates the shared query key', async () => {
    const queryClient = createConsoleQueryClient()

    await prefetchSkillsRouteQueries(queryClient)

    expect(listSkills).toHaveBeenCalledExactlyOnceWith({
      query: {
        limit: 20,
        page: 1,
      },
    })
    expect(
      queryClient.getQueryData(
        skillsListInfiniteOptions({
          keyword: '',
          selectedTags: [],
        }).queryKey,
      ),
    ).toEqual({
      pageParams: [1],
      pages: [{ data: [], has_more: false, limit: 20, page: 1, total: 0 }],
    })
  })

  it('parses keyword and semicolon-delimited tags from search params', async () => {
    const queryClient = createConsoleQueryClient()

    await prefetchSkillsRouteQueries(queryClient, '?keyword=%20refund%20&tag=support;sales')

    expect(listSkills).toHaveBeenCalledExactlyOnceWith({
      query: {
        keyword: 'refund',
        limit: 20,
        page: 1,
        tag: ['support', 'sales'],
      },
    })
    expect(
      queryClient.getQueryData(
        skillsListInfiniteOptions({
          keyword: 'refund',
          selectedTags: ['support', 'sales'],
        }).queryKey,
      ),
    ).toBeDefined()
  })

  it('accepts URLSearchParams and omits empty filters', async () => {
    const queryClient = createConsoleQueryClient()

    await prefetchSkillsRouteQueries(queryClient, new URLSearchParams('keyword=%20%20&tag='))

    expect(listSkills).toHaveBeenCalledExactlyOnceWith({
      query: {
        limit: 20,
        page: 1,
      },
    })
  })

  it('swallows prefetch errors without rejecting', async () => {
    const queryClient = createConsoleQueryClient()
    listSkills.mockRejectedValueOnce(new Error('network error'))

    await expect(prefetchSkillsRouteQueries(queryClient)).resolves.toBeUndefined()
  })
})
