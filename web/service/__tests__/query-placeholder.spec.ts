// @vitest-environment node

import type { Query } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'
import { keepPreviousDataForKey } from '@/service/query-placeholder'

function mockQuery(queryKey: readonly unknown[]) {
  return { queryKey } as unknown as Query
}

describe('keepPreviousDataForKey', () => {
  it('returns previous data when the previous query key shares the entity prefix', () => {
    const previousData = { data: [{ id: 'row-1' }], total: 1 }
    const placeholderData = keepPreviousDataForKey(
      consoleQuery.apps.byAppId.chatConversations.get.key({
        input: { params: { app_id: 'app-1' } },
        type: 'query',
      }),
    )

    const prevKey = consoleQuery.apps.byAppId.chatConversations.get.queryKey({
      input: { params: { app_id: 'app-1' }, query: { page: 1 } },
    })

    expect(placeholderData(previousData, mockQuery(prevKey))).toBe(previousData)
  })

  it('returns undefined when switching to a different entity ID', () => {
    const previousData = { data: [{ id: 'row-1' }], total: 1 }
    const placeholderData = keepPreviousDataForKey(
      consoleQuery.apps.byAppId.chatConversations.get.key({
        input: { params: { app_id: 'app-2' } },
        type: 'query',
      }),
    )

    const prevKey = consoleQuery.apps.byAppId.chatConversations.get.queryKey({
      input: { params: { app_id: 'app-1' }, query: { page: 1 } },
    })

    expect(placeholderData(previousData, mockQuery(prevKey))).toBeUndefined()
  })

  it('supports infinite query prefix matching scoped by knowledgeSpaceId', () => {
    const previousData = { pageParams: [null], pages: [{ items: [], next_cursor: null }] }
    const placeholderData = keepPreviousDataForKey(
      consoleQuery.knowledgeFs.spaces.byControlSpaceId.logicalDocuments.get.key({
        input: { params: { control_space_id: 'space-1' } },
        type: 'infinite',
      }),
    )

    const sameSpacePrevKey =
      consoleQuery.knowledgeFs.spaces.byControlSpaceId.logicalDocuments.get.infiniteKey({
        input: () => ({ params: { control_space_id: 'space-1' }, query: { status: 'failed' } }),
        initialPageParam: null as string | null,
      })
    const otherSpacePrevKey =
      consoleQuery.knowledgeFs.spaces.byControlSpaceId.logicalDocuments.get.infiniteKey({
        input: () => ({ params: { control_space_id: 'space-2' }, query: {} }),
        initialPageParam: null as string | null,
      })

    expect(placeholderData(previousData, mockQuery(sameSpacePrevKey))).toBe(previousData)
    expect(placeholderData(previousData, mockQuery(otherSpacePrevKey))).toBeUndefined()
    expect(placeholderData(previousData, undefined)).toBeUndefined()
  })
})
