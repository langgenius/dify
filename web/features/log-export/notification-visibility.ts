'use client'

import type { ConversationLogExportStatusResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { UseQueryOptions, UseQueryResult } from '@tanstack/react-query'
import { useQueries, useQuery } from '@tanstack/react-query'
import { atom, useAtomValue, useSetAtom } from 'jotai'
import {
  atomWithStorage,
  createJSONStorage,
  unstable_withStorageValidator as withStorageValidator,
} from 'jotai/utils'
import { useCallback, useEffect, useLayoutEffect } from 'react'
import { currentWorkspaceIdAtom } from '@/context/workspace-state'
import { consoleQuery } from '@/service/console'
import { getHttpErrorStatus } from '@/service/http-error'

const statusPollMs = 10_000
const notificationPollMs = 5_000
const notificationDeliveryWindowMs = 60_000

type ExportStatusQuery = UseQueryOptions<ConversationLogExportStatusResponse>
const watchedExportsAtom = atom(
  new Map<string, { workspaceId: string; statusQuery: ExportStatusQuery }>(),
)

export const watchLogExportNotificationAtom = atom(
  null,
  (get, set, taskId: string, statusQuery: ExportStatusQuery) => {
    const watched = get(watchedExportsAtom)
    const workspaceId = get(currentWorkspaceIdAtom)
    if (!workspaceId || watched.has(taskId)) return
    set(watchedExportsAtom, new Map(watched).set(taskId, { workspaceId, statusQuery }))
  },
)
const stopWatchingNotificationsAtom = atom(null, (get, set, taskIds: string[]) => {
  const watched = get(watchedExportsAtom)
  if (!taskIds.some((id) => watched.has(id))) return
  const remaining = new Map(watched)
  taskIds.forEach((id) => remaining.delete(id))
  set(watchedExportsAtom, remaining)
})

const openProgressTaskIdAtom = atom<string | null>(null)
const readyTaskIdsStorage = withStorageValidator(
  (value): value is string[] => Array.isArray(value) && value.every((id) => typeof id === 'string'),
)(createJSONStorage<unknown>(() => window.sessionStorage))
const seenReadyTaskIdsAtom = atomWithStorage<string[]>(
  'dify-log-export-seen-ready-tasks',
  [],
  readyTaskIdsStorage,
  { getOnInit: true },
)
const hiddenNotificationTaskIdsAtom = atom((get) => {
  const openTaskId = get(openProgressTaskIdAtom)
  const seenTaskIds = get(seenReadyTaskIdsAtom)
  return new Set(openTaskId ? [...seenTaskIds, openTaskId] : seenTaskIds)
})
const backgroundExportsAtom = atom((get) => {
  const watched = get(watchedExportsAtom)
  if (!watched.size) return []
  const workspaceId = get(currentWorkspaceIdAtom)
  const hiddenTaskIds = get(hiddenNotificationTaskIdsAtom)
  return [...watched].filter(
    ([id, task]) => task.workspaceId === workspaceId && !hiddenTaskIds.has(id),
  )
})

function canNoLongerReadTask(error: unknown) {
  const status = getHttpErrorStatus(error)
  return status === 401 || status === 403 || status === 404
}

function getLogExportTaskId(body: string): string | undefined {
  try {
    const parsed = JSON.parse(body) as { main?: unknown; log_export_task_id?: unknown } | null
    if (!parsed || typeof parsed !== 'object' || typeof parsed.main !== 'string') return undefined
    return typeof parsed.log_export_task_id === 'string' ? parsed.log_export_task_id : undefined
  } catch {
    return undefined
  }
}

export function useVisibleNotification(locale: string, enabled: boolean) {
  const stopWatching = useSetAtom(stopWatchingNotificationsAtom)
  const backgroundExports = useAtomValue(backgroundExportsAtom)
  const seenTaskIds = useAtomValue(seenReadyTaskIdsAtom)
  const hiddenTaskIds = useAtomValue(hiddenNotificationTaskIdsAtom)
  const { ready, finished } = useQueries({
    queries: enabled
      ? backgroundExports.map(
          ([, { statusQuery }]) =>
            ({
              ...statusQuery,
              meta: { ...statusQuery.meta, errorToast: false as const },
              staleTime: 0,
              retry: false,
              refetchOnWindowFocus: false,
              refetchOnReconnect: false,
              refetchInterval: ({ state }) => {
                if (state.status === 'error')
                  return canNoLongerReadTask(state.error) ? false : statusPollMs
                return state.data?.status === 'pending' || state.data?.status === 'processing'
                  ? statusPollMs
                  : false
              },
            }) satisfies ExportStatusQuery,
        )
      : [],
    combine: useCallback(
      (results: UseQueryResult<ConversationLogExportStatusResponse>[]) => {
        // READY can precede the worker associating the notice with the requester.
        const ready: { taskId: string; deadline: number }[] = []
        const finished: string[] = []
        backgroundExports.forEach(([taskId], index) => {
          const result = results[index]
          if (result?.isSuccess && result.data.status === 'ready')
            ready.push({ taskId, deadline: result.dataUpdatedAt + notificationDeliveryWindowMs })
          else if (
            (result?.isSuccess &&
              (result.data.status === 'failed' || result.data.status === 'canceled')) ||
            (result?.isError && canNoLongerReadTask(result.error))
          )
            finished.push(taskId)
        })
        return { ready, finished }
      },
      [backgroundExports],
    ),
  })
  const { data, dataUpdatedAt } = useQuery({
    ...consoleQuery.notification.get.queryOptions({ input: { query: { language: locale } } }),
    enabled,
    refetchInterval: ({ state }) => {
      const now = Date.now()
      if (!ready.some(({ deadline }) => deadline > now)) return false
      const notified = new Set(
        state.data?.notifications.map(({ body }) => getLogExportTaskId(body)),
      )
      return ready.some(({ taskId, deadline }) => deadline > now && !notified.has(taskId))
        ? notificationPollMs
        : false
    },
  })
  useEffect(() => {
    const now = Date.now()
    const done = [...seenTaskIds, ...finished]
    for (const { taskId, deadline } of ready) if (deadline <= now) done.push(taskId)
    for (const { body } of data?.notifications ?? []) {
      const taskId = getLogExportTaskId(body)
      if (taskId) done.push(taskId)
    }
    if (done.length) stopWatching(done)
  }, [finished, data, dataUpdatedAt, ready, seenTaskIds, stopWatching])
  return data?.notifications?.find(({ body }) => {
    const taskId = getLogExportTaskId(body)
    return !taskId || !hiddenTaskIds.has(taskId)
  })
}

export function useObserveLogExportProgress(taskId: string | null, ready: boolean) {
  const setOpenTaskId = useSetAtom(openProgressTaskIdAtom)
  const setSeenReadyTaskIds = useSetAtom(seenReadyTaskIdsAtom)

  useLayoutEffect(() => {
    if (!taskId) return
    setOpenTaskId(taskId)
    return () => setOpenTaskId((current) => (current === taskId ? null : current))
  }, [taskId, setOpenTaskId])

  useEffect(() => {
    if (!taskId || !ready) return
    const markReadySeen = () => {
      if (document.visibilityState === 'visible')
        setSeenReadyTaskIds((ids) => (ids.includes(taskId) ? ids : [...ids, taskId]))
    }
    markReadySeen()
    document.addEventListener('visibilitychange', markReadySeen)
    return () => document.removeEventListener('visibilitychange', markReadySeen)
  }, [taskId, ready, setSeenReadyTaskIds])
}
