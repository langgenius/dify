'use client'

import type { ConversationItem } from '../types'
import type { SessionControllerContext } from './controller-types'
import type { ConversationPageQueryData } from './queries'
import { useInfiniteQuery, useQueryClient } from '@tanstack/react-query'
import { useAtomValue, useSetAtom, useStore } from 'jotai'
import { useCallback, useEffect } from 'react'
import { consoleQuery } from '@/service/console'
import { requestErrorMessage } from './errors'
import { hasConversationRange, mergeConversation, mergeConversationPage } from './projection'
import {
  fetchQueryWithSignal,
  sessionConversationInfiniteOptions,
  sessionConversationPageQueryOptions,
} from './queries'
import {
  difyBuilderActiveSessionIdAtom,
  difyBuilderConversationAtom,
  difyBuilderConversationHasMoreAtom,
  difyBuilderConversationLoadingAtom,
  difyBuilderLocalUserMessageAtom,
  difyBuilderSessionBusyAtom,
  difyBuilderSessionLastErrorAtom,
  difyBuilderSessionViewAtom,
} from './state'

const toHistoryPage = (items: ConversationItem[], hasMore: boolean): ConversationPageQueryData => ({
  data: items as ConversationPageQueryData['data'],
  has_more: hasMore,
  first_seq: items[0]?.seq ?? null,
  last_seq: items.at(-1)?.seq ?? null,
})

export function useDifyBuilderSessionHistory({
  runEvents,
}: Pick<SessionControllerContext, 'runEvents'>) {
  const store = useStore()
  const queryClient = useQueryClient()
  const activeSessionId = useAtomValue(difyBuilderActiveSessionIdAtom)

  const historyQuery = useInfiniteQuery({
    ...sessionConversationInfiniteOptions(activeSessionId),
    enabled: false,
  })
  const { fetchNextPage } = historyQuery

  useEffect(
    () => () => {
      void queryClient.cancelQueries({
        queryKey: consoleQuery.difyBuilder.sessions.bySessionId.conversation.get.key({
          type: 'infinite',
        }),
      })
    },
    [queryClient],
  )

  const setConversation = useSetAtom(difyBuilderConversationAtom)

  const setConversationHasMore = useSetAtom(difyBuilderConversationHasMoreAtom)

  const setConversationLoading = useSetAtom(difyBuilderConversationLoadingAtom)

  const setLocalUserMessage = useSetAtom(difyBuilderLocalUserMessageAtom)

  const setLastError = useSetAtom(difyBuilderSessionLastErrorAtom)

  const writeInfiniteHistoryCache = useCallback(
    (sessionId: string, items: ConversationItem[], hasMore: boolean) => {
      queryClient.setQueryData(sessionConversationInfiniteOptions(sessionId).queryKey, {
        pages: [toHistoryPage(items, hasMore)],
        pageParams: [undefined],
      })
    },
    [queryClient],
  )

  const clearConversationCache = useCallback(
    (sessionId?: string | null) => {
      if (sessionId) {
        const key = sessionConversationInfiniteOptions(sessionId).queryKey
        void queryClient.cancelQueries({ queryKey: key, exact: true })
        queryClient.removeQueries({ queryKey: key, exact: true })
        return
      }
      const prefix = consoleQuery.difyBuilder.sessions.bySessionId.conversation.get.key()
      void queryClient.cancelQueries({ queryKey: prefix })
      queryClient.removeQueries({ queryKey: prefix })
    },
    [queryClient],
  )

  const confirmLocalUserMessage = useCallback(
    (sessionId: string, items: ConversationItem[]) => {
      setLocalUserMessage((current) => {
        if (!current || current.sessionId !== sessionId) return current
        return items.some(
          (item) =>
            item.kind === 'user' &&
            (current.turnId
              ? item.payload.turn_id === current.turnId
              : item.payload.text === current.text),
        )
          ? null
          : current
      })
    },
    [setLocalUserMessage],
  )

  const syncConversation = useCallback(
    async (
      sessionId: string,
      targetLastSeq: number,
      controller: AbortController,
      replaceWithLatest = false,
    ) => {
      if (store.get(difyBuilderSessionViewAtom)?.conversation_cleared) return true
      let items =
        replaceWithLatest || store.get(difyBuilderSessionViewAtom)?.session_id !== sessionId
          ? []
          : store.get(difyBuilderConversationAtom)
      let hasMore = store.get(difyBuilderConversationHasMoreAtom)

      if (replaceWithLatest || items.length === 0) {
        const page = await fetchQueryWithSignal(
          queryClient,
          sessionConversationPageQueryOptions(sessionId, {
            before_seq: targetLastSeq + 1,
            limit: 20,
          }),
          controller.signal,
        )
        if (
          controller.signal.aborted ||
          store.get(difyBuilderActiveSessionIdAtom) !== sessionId ||
          store.get(difyBuilderSessionViewAtom)?.conversation_cleared
        )
          return false
        const pageItems = page.data.filter((item) => item.seq <= targetLastSeq)
        items = mergeConversationPage(items, pageItems)
        hasMore = page.has_more
        setConversation(items)
        confirmLocalUserMessage(sessionId, items)
        setConversationHasMore(hasMore)
        writeInfiniteHistoryCache(sessionId, items, hasMore)
      }

      let lastSeq = items.at(-1)?.seq ?? -1
      while (lastSeq < targetLastSeq) {
        const page = await fetchQueryWithSignal(
          queryClient,
          sessionConversationPageQueryOptions(sessionId, {
            after_seq: lastSeq,
            limit: 100,
          }),
          controller.signal,
        )
        if (
          controller.signal.aborted ||
          store.get(difyBuilderActiveSessionIdAtom) !== sessionId ||
          store.get(difyBuilderSessionViewAtom)?.conversation_cleared
        )
          return false
        const boundedPage = page.data.filter((item) => item.seq <= targetLastSeq)
        const merged = mergeConversationPage(store.get(difyBuilderConversationAtom), boundedPage)
        const nextLastSeq = merged.at(-1)?.seq ?? -1
        if (nextLastSeq <= lastSeq) return false
        items = merged
        lastSeq = nextLastSeq
        setConversation(items)
        confirmLocalUserMessage(sessionId, boundedPage)
        writeInfiniteHistoryCache(sessionId, items, hasMore)
        if (!page.has_more) break
      }
      const view = store.get(difyBuilderSessionViewAtom)
      if (lastSeq >= targetLastSeq && view?.session_id === sessionId)
        runEvents?.restoreRun(sessionId, items)
      return lastSeq >= targetLastSeq
    },
    [
      confirmLocalUserMessage,
      queryClient,
      runEvents,
      setConversation,
      setConversationHasMore,
      store,
      writeInfiniteHistoryCache,
    ],
  )

  const syncConversationRange = useCallback(
    async (
      sessionId: string,
      afterSequence: number,
      targetLastSeq: number,
      controller: AbortController,
    ) => {
      let items = store.get(difyBuilderConversationAtom)
      let cursor = afterSequence

      while (cursor < targetLastSeq) {
        const sequences = new Set(items.map((item) => item.seq))
        while (cursor < targetLastSeq && sequences.has(cursor + 1)) cursor += 1
        if (cursor >= targetLastSeq) break

        const page = await fetchQueryWithSignal(
          queryClient,
          sessionConversationPageQueryOptions(sessionId, {
            after_seq: cursor,
            limit: 100,
          }),
          controller.signal,
        )
        if (
          controller.signal.aborted ||
          store.get(difyBuilderActiveSessionIdAtom) !== sessionId ||
          store.get(difyBuilderSessionViewAtom)?.conversation_cleared
        )
          return false
        const boundedPage = page.data.filter((item) => item.seq <= targetLastSeq)
        const merged = mergeConversationPage(store.get(difyBuilderConversationAtom), boundedPage)
        const mergedSequences = new Set(merged.map((item) => item.seq))
        let nextCursor = cursor
        while (nextCursor < targetLastSeq && mergedSequences.has(nextCursor + 1)) nextCursor += 1
        if (nextCursor === cursor) return false
        items = merged
        cursor = nextCursor
        setConversation(items)
        confirmLocalUserMessage(sessionId, boundedPage)
        writeInfiniteHistoryCache(sessionId, items, store.get(difyBuilderConversationHasMoreAtom))
      }

      const complete = hasConversationRange(items, afterSequence, targetLastSeq)
      const view = store.get(difyBuilderSessionViewAtom)
      if (complete && view?.session_id === sessionId) runEvents?.restoreRun(sessionId, items)
      return complete
    },
    [
      confirmLocalUserMessage,
      queryClient,
      runEvents,
      setConversation,
      store,
      writeInfiniteHistoryCache,
    ],
  )

  const loadOlderConversation = useCallback(async () => {
    const view = store.get(difyBuilderSessionViewAtom)
    const items = store.get(difyBuilderConversationAtom)
    const firstItem = items[0]
    if (
      !view ||
      !firstItem ||
      !store.get(difyBuilderConversationHasMoreAtom) ||
      store.get(difyBuilderConversationLoadingAtom) ||
      store.get(difyBuilderSessionBusyAtom)
    )
      return false

    const infiniteKey = sessionConversationInfiniteOptions(view.session_id).queryKey
    writeInfiniteHistoryCache(view.session_id, items, true)
    setConversationLoading(true)
    try {
      const result =
        activeSessionId === view.session_id
          ? await fetchNextPage({ cancelRefetch: false, throwOnError: true })
          : {
              data: await queryClient.infiniteQuery({
                ...sessionConversationInfiniteOptions(view.session_id),
                pages: 2,
              }),
            }
      if (store.get(difyBuilderSessionViewAtom)?.session_id !== view.session_id) return false
      const latestPage = result.data?.pages.at(-1)
      if (!latestPage) return false
      const merged = mergeConversation(latestPage.data, store.get(difyBuilderConversationAtom))
      setConversation(merged)
      confirmLocalUserMessage(view.session_id, latestPage.data)
      runEvents?.restoreRun(view.session_id, merged)
      setConversationHasMore(latestPage.has_more)
      writeInfiniteHistoryCache(view.session_id, merged, latestPage.has_more)
      return latestPage.data.length > 0
    } catch (error) {
      const aborted = error instanceof Error && error.name === 'CancelledError'
      if (!aborted) {
        const message = await requestErrorMessage(error)
        if (store.get(difyBuilderSessionViewAtom)?.session_id === view.session_id)
          setLastError(message)
      }
      return false
    } finally {
      if (queryClient.isFetching({ queryKey: infiniteKey, exact: true }) === 0)
        setConversationLoading(false)
    }
  }, [
    activeSessionId,
    confirmLocalUserMessage,
    fetchNextPage,
    queryClient,
    runEvents,
    setConversation,
    setConversationHasMore,
    setConversationLoading,
    setLastError,
    store,
    writeInfiniteHistoryCache,
  ])

  return {
    clearConversationCache,
    confirmLocalUserMessage,
    syncConversation,
    syncConversationRange,
    loadOlderConversation,
  }
}
