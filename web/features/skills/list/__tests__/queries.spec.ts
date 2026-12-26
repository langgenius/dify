// @vitest-environment node

import { createConsoleQueryClient } from '@/test/console/query-data'
import { parseSkillsRouteQuery, skillsListInfiniteOptions } from '../queries'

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

  it('parses default, keyword, and semicolon-delimited tag search params', () => {
    expect(parseSkillsRouteQuery()).toEqual({
      keyword: '',
      selectedTags: [],
    })
    expect(parseSkillsRouteQuery('?keyword=%20refund%20&tag=support;sales')).toEqual({
      keyword: ' refund ',
      selectedTags: ['support', 'sales'],
    })
    expect(parseSkillsRouteQuery(new URLSearchParams('keyword=%20%20&tag='))).toEqual({
      keyword: '  ',
      selectedTags: [],
    })
  })

  it('builds infinite options matching parsed query params and populates the shared query key', async () => {
    const queryClient = createConsoleQueryClient()
    const query = parseSkillsRouteQuery('?keyword=%20refund%20&tag=support;sales')
    const options = skillsListInfiniteOptions(query)

    await queryClient.infiniteQuery(options)

    expect(listSkills).toHaveBeenCalledExactlyOnceWith({
      query: {
        keyword: 'refund',
        limit: 20,
        page: 1,
        tag: ['support', 'sales'],
      },
    })
    expect(queryClient.getQueryData(options.queryKey)).toEqual({
      pageParams: [1],
      pages: [{ data: [], has_more: false, limit: 20, page: 1, total: 0 }],
    })
  })

  it('omits empty keyword and tag filters from request inputs', async () => {
    const queryClient = createConsoleQueryClient()
    const options = skillsListInfiniteOptions(
      parseSkillsRouteQuery(new URLSearchParams('keyword=%20%20&tag=')),
    )

    await queryClient.infiniteQuery(options)

    expect(listSkills).toHaveBeenCalledExactlyOnceWith({
      query: {
        limit: 20,
        page: 1,
      },
    })
  })
})
