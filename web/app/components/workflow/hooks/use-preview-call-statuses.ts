import type {
  PreviewCallStatus,
  PreviewCallStatusPage,
} from '@dify/contracts/api/console/apps/types.gen'
import type { CallStatusLookup } from './preview-call-status'
import type { NodeTracing } from '@/types/workflow'
import { useQueryClient } from '@tanstack/react-query'
import { delay } from 'es-toolkit/promise'
import { produce } from 'immer'
import { useEffect, useEffectEvent } from 'react'
import { consoleClient } from '@/service/console'
import { getHttpErrorStatus } from '@/service/http-error'
import { updateDraftCallCache } from '../run/subagent-calls/use-call-logs'
import { useWorkflowStore } from '../store/workflow'
import {
  applyCallStatuses,
  hasPendingPreviewCalls,
  indexCallStatuses,
  normalizeId,
  previewTraces,
} from './preview-call-status'

const retryInterval = 1000
const maxAttempts = 15

async function pollPreviewCalls(
  appId: string,
  runId: string,
  signal: AbortSignal,
  onResult: (runId: string, items: PreviewCallStatus[]) => void,
) {
  const params = { app_id: appId, workflow_run_id: runId }
  for (let attempt = 0; attempt < maxAttempts && !signal.aborted; attempt++) {
    // Calls on earlier pages can change between polls. Cursors only apply within a single pass.
    const items: PreviewCallStatus[] = []
    let cursor: string | null = null
    do {
      let page: PreviewCallStatusPage
      try {
        page = await consoleClient.apps.byAppId.workflowRuns.byWorkflowRunId.agentCallStatuses.get(
          { params, query: { limit: 100, ...(cursor ? { after_call_id: cursor } : {}) } },
          { signal },
        )
      } catch (error) {
        const status = getHttpErrorStatus(error)
        if (signal.aborted || (status && [400, 401, 403, 404].includes(status))) return
        break
      }
      if (signal.aborted || normalizeId(page.workflow_run_id) !== normalizeId(runId)) return
      items.push(...page.items)
      // Commit a full pass so an earlier page can't end polling before a later one is read.
      if (!page.next_call_id) onResult(runId, items)
      if (cursor && cursor === page.next_call_id) break
      cursor = page.next_call_id
    } while (cursor && !signal.aborted)
    if (attempt + 1 < maxAttempts) await delay(retryInterval, { signal }).catch(() => {})
  }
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
    if (draftRun) {
      for (const trace of previewTraces(current.tracing)) {
        const updates = lookup(trace)
        if (updates) updateDraftCallCache(queryClient, appId, trace, updates)
      }
    }
  })

  // workflow_finished and the stream drain timeout both precede the child's stop confirmation.
  // Own this request for the lifetime of the selected preview, independently of either stream.
  useEffect(() => {
    if (!pending || !appId || !runId) return
    const controller = new AbortController()
    const signal = AbortSignal.any([
      controller.signal,
      workflowStore.getState().debugPreviewController.signal,
      AbortSignal.timeout(maxAttempts * retryInterval),
    ])
    void pollPreviewCalls(appId, runId, signal, applyResult)
    return () => controller.abort()
  }, [appId, pending, runId, workflowStore])
}
