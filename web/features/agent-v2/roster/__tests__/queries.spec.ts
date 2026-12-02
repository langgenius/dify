import { consoleQuery } from '@/service/console'
import { createConsoleQueryClient } from '@/test/console/query-data'
import {
  buildDifyRosterQueryInput,
  difyRosterInfiniteOptions,
  externalRosterInfiniteOptions,
  prefetchAgentsRouteQueries,
} from '../queries'

const researchTagId = '00000000-0000-4000-8000-000000000011'
const financeTagId = '00000000-0000-4000-8000-000000000012'

const listDifyAgents = vi.hoisted(() => vi.fn())
const listExternalAgents = vi.hoisted(() => vi.fn())
const getExternalCapabilities = vi.hoisted(() => vi.fn())

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'agent.get': listDifyAgents,
      'externalAgents.get': listExternalAgents,
      'externalAgents.capabilities.get': getExternalCapabilities,
    }),
  }
})

describe('agents roster queries', () => {
  beforeEach(() => {
    listDifyAgents.mockReset().mockResolvedValue({
      data: [],
      has_more: false,
      page: 1,
      publication_counts: { drafts: 0, published: 0 },
    })
    listExternalAgents.mockReset().mockResolvedValue({
      disabled_count: 0,
      enabled_count: 0,
      items: [],
      limit: 20,
      page: 1,
      total: 0,
    })
    getExternalCapabilities.mockReset().mockResolvedValue({
      enabled: true,
    })
  })

  it('builds dify roster query inputs with optional filters omitted when inactive', () => {
    expect(
      buildDifyRosterQueryInput(1, {
        createdByMe: false,
        filter: 'all',
        keyword: '   ',
        sortBy: 'last_modified',
        tagIds: [],
      }),
    ).toEqual({
      query: {
        limit: 30,
        page: 1,
        sort_by: 'last_modified',
      },
    })

    expect(
      buildDifyRosterQueryInput(2, {
        createdByMe: true,
        filter: 'drafts',
        keyword: ' Analyst ',
        sortBy: 'recently_created',
        tagIds: [researchTagId],
      }),
    ).toEqual({
      query: {
        is_created_by_me: true,
        limit: 30,
        name: 'Analyst',
        page: 2,
        publication_status: 'drafts',
        sort_by: 'recently_created',
        tag_ids: [researchTagId],
      },
    })
  })

  it('prefetches the default dify roster query and populates the shared query key', async () => {
    const queryClient = createConsoleQueryClient()

    await prefetchAgentsRouteQueries(queryClient)

    expect(listDifyAgents).toHaveBeenCalledExactlyOnceWith({
      query: {
        limit: 30,
        page: 1,
        sort_by: 'last_modified',
      },
    })
    expect(listExternalAgents).not.toHaveBeenCalled()
    expect(getExternalCapabilities).not.toHaveBeenCalled()
    expect(
      queryClient.getQueryData(
        difyRosterInfiniteOptions({
          createdByMe: false,
          filter: 'all',
          keyword: '',
          sortBy: 'last_modified',
          tagIds: [],
        }).queryKey,
      ),
    ).toEqual({
      pageParams: [1],
      pages: [
        {
          data: [],
          has_more: false,
          page: 1,
          publication_counts: { drafts: 0, published: 0 },
        },
      ],
    })
  })

  it('parses dify roster search params and drops invalid UUID tags', async () => {
    const queryClient = createConsoleQueryClient()

    await prefetchAgentsRouteQueries(
      queryClient,
      `?keyword=Analyst&filter=drafts&created_by_me=true&sort_by=recently_created&tag_ids=${researchTagId.toUpperCase()};not-a-uuid;${financeTagId}`,
    )

    expect(listDifyAgents).toHaveBeenCalledExactlyOnceWith({
      query: {
        is_created_by_me: true,
        limit: 30,
        name: 'Analyst',
        page: 1,
        publication_status: 'drafts',
        sort_by: 'recently_created',
        tag_ids: [researchTagId, financeTagId],
      },
    })
    expect(
      queryClient.getQueryData(
        difyRosterInfiniteOptions({
          createdByMe: true,
          filter: 'drafts',
          keyword: 'Analyst',
          sortBy: 'recently_created',
          tagIds: [researchTagId, financeTagId],
        }).queryKey,
      ),
    ).toBeDefined()
  })

  it('prefetches external roster list and capabilities when agent_type=external', async () => {
    const queryClient = createConsoleQueryClient()

    await prefetchAgentsRouteQueries(
      queryClient,
      new URLSearchParams(
        `agent_type=external&external_keyword=%20Support%20&external_status=enabled&external_connected_by_me=true&external_sort_by=earliest_created&external_tag_ids=${researchTagId}`,
      ),
    )

    expect(listDifyAgents).not.toHaveBeenCalled()
    expect(getExternalCapabilities).toHaveBeenCalledOnce()
    expect(listExternalAgents).toHaveBeenCalledExactlyOnceWith({
      query: {
        connected_by_me: true,
        enabled: true,
        keyword: 'Support',
        limit: 20,
        page: 1,
        sort_by: 'created_at',
        sort_order: 'asc',
        tag_ids: [researchTagId],
      },
    })
    expect(
      queryClient.getQueryData(consoleQuery.externalAgents.capabilities.get.queryKey()),
    ).toEqual({ enabled: true })
    expect(
      queryClient.getQueryData(
        externalRosterInfiniteOptions({
          connectedByMe: true,
          keyword: 'Support',
          sortBy: 'earliest_created',
          status: 'enabled',
          tagIds: [researchTagId],
        }).queryKey,
      ),
    ).toBeDefined()
  })

  it('swallows prefetch errors for both dify and external routes', async () => {
    const queryClient = createConsoleQueryClient()
    listDifyAgents.mockRejectedValueOnce(new Error('dify failed'))
    getExternalCapabilities.mockRejectedValueOnce(new Error('capabilities failed'))
    listExternalAgents.mockRejectedValueOnce(new Error('external failed'))

    await expect(prefetchAgentsRouteQueries(queryClient)).resolves.toBeUndefined()
    await expect(
      prefetchAgentsRouteQueries(queryClient, '?agent_type=external'),
    ).resolves.toBeDefined()
  })
})
