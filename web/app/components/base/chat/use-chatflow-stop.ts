import type { ChatItem, WorkflowProcess } from './types'
import type { StreamCallbacks } from '@/service/event-stream'
import type { WorkflowFinishedResponse } from '@/types/workflow'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { noop } from 'es-toolkit/function'
import { produce } from 'immer'
import { useCallback, useEffect, useRef } from 'react'
import { abortStoppedStream, streamEvents } from '@/service/event-stream'
import { workflowRunEventsRequest } from '@/service/workflow-events'
import { runWithCleanup } from '@/utils/run-with-cleanup'
import { settleActiveTraces } from '@/utils/workflow-run-status'

// Without a terminal event the client only knows that a stop has been requested.
export function settleChatflow(
  item: ChatItem,
  result?: Pick<WorkflowFinishedResponse['data'], 'status' | 'error'>,
) {
  if (!item.workflowProcess) return
  // After the stop button disappears Answer compares the process by reference.
  // Publish the late terminal event as a new snapshot, including its changed traces.
  item.workflowProcess = produce(item.workflowProcess, (process) => {
    const status = (result?.status ?? 'stop_unconfirmed') as WorkflowProcess['status']
    process.status = status
    process.error = status === 'stopped' ? undefined : result?.error
    process.pauseReasons = undefined
    if (status === 'stopped' || status === 'stop_unconfirmed')
      settleActiveTraces(process.tracing, status === 'stopped')
    else if (status === 'failed' || status === 'succeeded') {
      for (const trace of process.tracing) {
        if (trace.status === 'stop_unconfirmed') trace.status = status
      }
    }
  })
}

type Finish = NonNullable<StreamCallbacks['onWorkflowFinished']>

// The stop receipt only acknowledges dispatch. Keep the original stream for the last call
// snapshots and ask for the same run's recorded result if workflow_finished is missing.
export function useChatflowStop() {
  // The task and stream stay live until the server accepts the request. A new run,
  // a restart or a terminal event invalidates both the receipt and any pending replay.
  const pendingRef = useRef<symbol | null>(null)
  const requestStop = useCallback(
    async (
      stop: (taskId: string) => void | Promise<unknown>,
      taskId: string,
      onError?: (error: unknown) => void,
    ) => {
      if (pendingRef.current) return false
      const attempt = Symbol('stop request')
      pendingRef.current = attempt
      return await runWithCleanup(
        async () => {
          try {
            await stop(taskId)
            return pendingRef.current === attempt
          } catch (error) {
            if (pendingRef.current === attempt) onError?.(error)
            return false
          }
        },
        () => {
          if (pendingRef.current === attempt) pendingRef.current = null
        },
      )
    },
    [],
  )
  const timeout = useTimeout()
  const replayDelay = useTimeout()
  const drainingRef = useRef<AbortController | null>(null)
  const replayRef = useRef<AbortController | null>(null)
  const cancelReplay = useCallback(
    (keepInFlight = false) => {
      if (keepInFlight && replayRef.current) return
      pendingRef.current = null
      replayDelay.clear()
      if (replayRef.current) abortStoppedStream(replayRef.current)
      replayRef.current = null
      if (!drainingRef.current) timeout.clear()
    },
    [replayDelay, timeout],
  )
  const completeOriginal = useCallback(() => {
    drainingRef.current = null
    if (!pendingRef.current) timeout.clear()
  }, [timeout])
  const retire = useCallback(() => {
    timeout.clear()
    cancelReplay()
    if (drainingRef.current) abortStoppedStream(drainingRef.current)
    drainingRef.current = null
  }, [timeout, cancelReplay])
  useEffect(() => retire, [retire])

  const awaitTerminalFrame = useCallback(
    (
      controller: AbortController | null,
      runId: string,
      isPublicAPI: boolean,
      onFinished?: Finish,
      onAgentLog?: StreamCallbacks['onAgentLog'],
    ) => {
      drainingRef.current = controller
      // Bound stalled requests. Each stream ends at its own workflow_finished.
      timeout.start(5000, retire)
      if (!onFinished) return
      const replay = Symbol('stop replay')
      pendingRef.current = replay
      replayDelay.start(1500, () => {
        const completeReplay = () => {
          if (pendingRef.current !== replay) return
          replayRef.current = null
          pendingRef.current = null
          if (!drainingRef.current) timeout.clear()
        }
        streamEvents(workflowRunEventsRequest(runId, { isPublicAPI }), {
          isPublicAPI,
          getAbortController: (value) => {
            replayRef.current = value
          },
          // A failed readback leaves the existing Stop unconfirmed indication in place.
          onNotifyError: noop,
          onError: completeReplay,
          onCompleted: completeReplay,
          onAgentLog: (event) => {
            if (pendingRef.current === replay) onAgentLog?.(event)
          },
          onWorkflowFinished: (event) => {
            if (event.workflow_run_id !== runId || pendingRef.current !== replay) return
            if (isPublicAPI) retire()
            onFinished(event)
          },
        })
      })
    },
    [replayDelay, retire, timeout],
  )

  return { requestStop, awaitTerminalFrame, cancelReplay, completeOriginal, retire }
}
