import type {
  PreviewCallStatus,
  PreviewCallStatusPage,
} from '@dify/contracts/api/console/apps/types.gen'
import type { CallStatusLookup } from './preview-call-status'
import type { NodeTracing } from '@/types/workflow'
import { QueryObserver, useQueryClient } from '@tanstack/react-query'
import { produce } from 'immer'
import { useEffect, useEffectEvent } from 'react'
import { consoleClient } from '@/service/console'
import { getHttpErrorStatus } from '@/service/http-error'
import { useWorkflowStore } from '../store/workflow'
import {
  applyCallStatuses,
  hasPendingPreviewCalls,
  indexCallStatuses,
  normalizeId,
} from './preview-call-status'

const retryInterval = 1000
const maxAttempts = 15

// Calls on earlier pages can change. Start each refetch at page one and publish only a full pass.
async function fetchPreviewCalls(appId: string, runId: string, signal: AbortSignal) {
  const params = { app_id: appId, workflow_run_id: runId }
  const items: PreviewCallStatus[] = []
  const cursors = new Set<string>()
  let cursor: string | null = null
  do {
    signal.throwIfAborted()
    const page: PreviewCallStatusPage =
      await consoleClient.apps.byAppId.workflowRuns.byWorkflowRunId.agentCallStatuses.get(
        { params, query: { limit: 100, ...(cursor ? { after_call_id: cursor } : {}) } },
        { signal },
      )
    if (normalizeId(page.workflow_run_id) !== normalizeId(runId)) return null
    items.push(...page.items)
    cursor = page.next_call_id
    if (cursor && cursors.has(cursor)) throw new Error('Repeated preview call status cursor')
    if (cursor) cursors.add(cursor)
  } while (cursor)
  return items
}

type PreviewRun = {
  appId?: string
  runId?: string
  status?: string
  tracing?: NodeTracing[]
  updateAnswer?: (lookup: CallStatusLookup) => void
}

export function usePreviewCallStatuses({
  appId,
  runId,
  status,
  tracing,
  updateAnswer,
}: PreviewRun) {
  const workflowStore = useWorkflowStore()
  const queryClient = useQueryClient()
  const draftRun = !updateAnswer
  const pending =
    (status === 'stopped' || status === 'stop_unconfirmed') &&
    hasPendingPreviewCalls(tracing, draftRun)
  const applyResult = useEffectEvent((requestedRun: string, items: PreviewCallStatus[]) => {
    if (!pending || !appId || runId !== requestedRun) return
    const lookup = indexCallStatuses(items)
    updateAnswer?.(lookup)
    const { workflowRunningData: current, setWorkflowRunningData } = workflowStore.getState()
    if (!current?.result.id || normalizeId(current.result.id) !== normalizeId(runId)) return
    const next = produce(current, (draft) => {
      applyCallStatuses(draft.tracing, lookup, draftRun)
    })
    if (next !== current) setWorkflowRunningData(next)
  })

  // workflow_finished and the stream drain timeout both precede the child's stop confirmation.
  // Own this request for the lifetime of the selected preview, independently of either stream.
  useEffect(() => {
    if (!pending || !appId || !runId) return
    const lifetime = AbortSignal.any([
      workflowStore.getState().debugPreviewController.signal,
      AbortSignal.timeout(maxAttempts * retryInterval),
    ])
    if (lifetime.aborted) return
    const observer = new QueryObserver(queryClient, {
      queryKey: ['preview-call-statuses', appId, runId],
      queryFn: ({ signal }) => fetchPreviewCalls(appId, runId, signal),
      retry: false,
      refetchInterval: ({ state }) => {
        const status = getHttpErrorStatus(state.error)
        if (status && [400, 401, 403, 404].includes(status)) return false
        if (state.data === null || state.dataUpdateCount + state.errorUpdateCount >= maxAttempts)
          return false
        return retryInterval
      },
      refetchIntervalInBackground: true,
      refetchOnWindowFocus: false,
      refetchOnReconnect: false,
      gcTime: 0,
      meta: { errorToast: false },
    })
    // Keep only the run snapshot for closed rows. Draft details merge it when rendered.
    const unsubscribe = observer.subscribe(({ data, isSuccess, isFetching }) => {
      if (isSuccess && !isFetching && data) applyResult(runId, data)
    })
    lifetime.addEventListener('abort', unsubscribe, { once: true })
    return () => {
      lifetime.removeEventListener('abort', unsubscribe)
      unsubscribe()
    }
  }, [appId, pending, runId, workflowStore, queryClient])
}
