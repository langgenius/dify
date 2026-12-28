import type { KnowledgeFsLogicalDocumentListResponse } from '@dify/contracts/api/console/knowledge-fs/types.gen'
import type { DocumentFilter } from '../query-state'
import type { consoleClient } from '@/service/console'
import { zKnowledgeFsLogicalDocumentListResponse } from '@dify/contracts/api/console/knowledge-fs/zod.gen'
import { useInfiniteQuery } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { logicalDocumentsInfiniteOptions } from '../queries'

const getLogicalDocuments = vi.hoisted(() =>
  vi.fn<
    (
      input: Parameters<
        typeof consoleClient.knowledgeFs.spaces.byControlSpaceId.logicalDocuments.get
      >[0],
    ) => Promise<KnowledgeFsLogicalDocumentListResponse>
  >(),
)

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'knowledgeFs.spaces.byControlSpaceId.logicalDocuments.get': getLogicalDocuments,
    }),
  }
})

const documentsPage = (
  items: Array<{ id: string; title: string }>,
  spaceId = 'space-1',
): KnowledgeFsLogicalDocumentListResponse =>
  zKnowledgeFsLogicalDocumentListResponse.parse({
    data: items.map(({ id, title }) => ({
      id,
      title,
      knowledge_space_id: spaceId,
      row_version: 1,
      status: 'ready',
      enabled: true,
      active: null,
      created_at: '2026-07-20T10:00:00Z',
      updated_at: '2026-07-20T10:00:00Z',
      user_metadata: {},
    })),
    next_cursor: null,
  })

describe('logicalDocumentsInfiniteOptions', () => {
  beforeEach(() => {
    getLogicalDocuments.mockReset()
  })

  it('keeps previous document rows while a filter/search request is pending in the same space, and resets across spaces', async () => {
    const filteredDeferred = createDeferred<KnowledgeFsLogicalDocumentListResponse>()
    const otherSpaceDeferred = createDeferred<KnowledgeFsLogicalDocumentListResponse>()

    getLogicalDocuments.mockImplementation(async ({ params, query }) => {
      if (params.control_space_id === 'space-2') return otherSpaceDeferred.promise
      if (query?.query === 'handbook') return filteredDeferred.promise
      return documentsPage([{ id: 'doc-1', title: 'Architecture Guide' }], params.control_space_id)
    })

    const { wrapper } = createConsoleQueryWrapper()
    const { result, rerender } = renderHook(
      ({ spaceId, search, filter }: { spaceId: string; search: string; filter: DocumentFilter }) =>
        useInfiniteQuery(logicalDocumentsInfiniteOptions(spaceId, { search, filter })),
      {
        initialProps: { spaceId: 'space-1', search: '', filter: 'all' as DocumentFilter },
        wrapper,
      },
    )

    await waitFor(() =>
      expect(result.current.data?.pages[0]?.data.map((item) => item.title)).toEqual([
        'Architecture Guide',
      ]),
    )

    rerender({ spaceId: 'space-1', search: 'handbook', filter: 'all' })

    await waitFor(() => expect(result.current.isPlaceholderData).toBe(true))
    expect(result.current.isPending).toBe(false)
    expect(result.current.data?.pages[0]?.data.map((item) => item.title)).toEqual([
      'Architecture Guide',
    ])

    await act(async () => {
      filteredDeferred.resolve(documentsPage([{ id: 'doc-2', title: 'Handbook' }], 'space-1'))
    })

    await waitFor(() =>
      expect(result.current.data?.pages[0]?.data.map((item) => item.title)).toEqual(['Handbook']),
    )
    expect(result.current.isPlaceholderData).toBe(false)

    rerender({ spaceId: 'space-2', search: '', filter: 'all' })

    await waitFor(() => expect(result.current.isPending).toBe(true))
    expect(result.current.data).toBeUndefined()
    expect(result.current.isPlaceholderData).toBe(false)
  })
})
