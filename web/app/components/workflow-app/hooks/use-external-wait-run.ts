import type {
  WorkflowRunDetailResponse,
  WorkflowRunNodeExecutionResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import type { QueryClient } from '@tanstack/react-query'
import { QueryObserver, useQueryClient } from '@tanstack/react-query'
import { produce } from 'immer'
import { useCallback, useEffect, useEffectEvent, useRef } from 'react'
import { useStoreApi } from 'reactflow'
import { getFilesInLogs } from '@/app/components/base/file-uploader/utils'
import { useCollaborativeWorkflow } from '@/app/components/workflow/hooks/use-collaborative-workflow'
import { useSettleWorkflowCanvas } from '@/app/components/workflow/hooks/use-workflow-run-event/use-workflow-stopped'
import { isExternalAgentWaiting } from '@/app/components/workflow/nodes/agent-v2/execution'
import { useWorkflowStore } from '@/app/components/workflow/store/workflow'
import { NodeRunningStatus } from '@/app/components/workflow/types'
import { consoleQuery } from '@/service/console'
import { mergeExternalRunTracing } from './external-run-tracing'

const POLL_INTERVAL = 1500
const activeStatuses = ['paused', 'running']

type RunSnapshot = {
  run: WorkflowRunDetailResponse
  executions: WorkflowRunNodeExecutionResponse[]
}

function snapshotKey(appId: string, runId: string) {
  return ['external-agent-run-snapshot', { app_id: appId, run_id: runId }] as const
}

// A stop receipt can race a resume or a terminal result. Let the active poller
// reconcile both the canvas and the Chatflow answer from the same snapshot.
export function refreshExternalWaitRun(client: QueryClient, appId: string, runId: string) {
  const filters = { queryKey: snapshotKey(appId, runId), exact: true, type: 'active' } as const
  if (!client.getQueryCache().find(filters)) return false
  void client.refetchQueries(filters)
  return true
}

/** Bridges the asynchronous engine read model into the existing SSE-owned run store. */
export function useExternalWaitRun(
  appId: string,
  onCompleted: (run: WorkflowRunDetailResponse) => void,
  onSnapshot?: (
    run: WorkflowRunDetailResponse,
    executions: WorkflowRunNodeExecutionResponse[],
  ) => void,
  onHumanInputWait?: (runId: string) => void,
) {
  const workflowStore = useWorkflowStore()
  const flowStore = useStoreApi()
  const queryClient = useQueryClient()
  const { setNodes } = useCollaborativeWorkflow()
  const settleCanvas = useSettleWorkflowCanvas()
  const discardRef = useRef<() => void>(() => {})
  const complete = useEffectEvent(onCompleted)
  const resumeHumanInput = useEffectEvent((runId: string) => onHumanInputWait?.(runId))
  const snapshot = useEffectEvent(
    (run: WorkflowRunDetailResponse, executions: WorkflowRunNodeExecutionResponse[]) =>
      onSnapshot?.(run, executions),
  )

  useEffect(() => {
    let activeRunId: string | undefined
    let ignoredRunId: string | undefined
    let stopObserving: (() => void) | undefined
    const stop = () => {
      activeRunId = undefined
      stopObserving?.()
      stopObserving = undefined
    }

    const applySnapshot = (
      run: WorkflowRunDetailResponse,
      executions: WorkflowRunNodeExecutionResponse[],
    ) => {
      const { workflowRunningData, setWorkflowRunningData } = workflowStore.getState()
      if (!workflowRunningData || !run.status) return
      const tracing = mergeExternalRunTracing(workflowRunningData.tracing, executions, run.status)
      const humanInputWait = executions.some(
        (execution) => execution.status === 'paused' && execution.node_type === 'human-input',
      )
      const externalWait =
        run.status === 'paused' &&
        (executions.some(isExternalAgentWaiting) ||
          (!humanInputWait && Boolean(workflowRunningData.result.external_wait)))
      const next = produce(workflowRunningData, (draft) => {
        draft.result = {
          ...draft.result,
          status: run.status!,
          outputs:
            run.outputs == null || typeof run.outputs === 'string'
              ? (run.outputs ?? undefined)
              : JSON.stringify(run.outputs),
          error: run.error ?? undefined,
          elapsed_time: run.elapsed_time ?? undefined,
          total_tokens: run.total_tokens ?? undefined,
          total_steps: run.total_steps ?? undefined,
          finished_at: run.finished_at ?? undefined,
          exceptions_count: run.exceptions_count ?? undefined,
          external_wait: externalWait,
          human_input_wait: run.status === 'paused' && humanInputWait,
          // The existing result renderer consumes grouped files, also produced by the SSE owner.
          files: getFilesInLogs(run.outputs) as unknown as typeof draft.result.files,
        }
        draft.tracing = tracing
        if (run.outputs && typeof run.outputs === 'object' && !Array.isArray(run.outputs)) {
          const values = Object.values(run.outputs)
          if (values.length === 1 && typeof values[0] === 'string') {
            draft.resultText = values[0]
            draft.resultTabActive = true
          }
        }
      })
      if (next !== workflowRunningData) setWorkflowRunningData(next)
      const byNode = new Map(
        tracing
          .filter((execution) => execution.node_id)
          .map((execution) => [execution.node_id, execution]),
      )
      const currentNodes = flowStore.getState().getNodes()
      const nextNodes = produce(currentNodes, (nodes) => {
        for (const node of nodes) {
          const execution = byNode.get(node.id)
          if (
            execution?.status &&
            Object.values(NodeRunningStatus).includes(execution.status as NodeRunningStatus)
          )
            node.data._runningStatus = execution.status as NodeRunningStatus
        }
      })
      if (currentNodes !== nextNodes) setNodes(nextNodes, false)
      if (run.status === 'stopped') settleCanvas(NodeRunningStatus.Stopped)
      return run.status === 'paused' && humanInputWait
    }

    const observe = (runId: string) => {
      activeRunId = runId
      const input = { params: { app_id: appId, run_id: runId } }
      const query = consoleQuery.apps.byAppId.workflowRuns.byRunId
      const observer = new QueryObserver<RunSnapshot>(queryClient, {
        queryKey: snapshotKey(appId, runId),
        queryFn: async () => {
          const meta = { errorToast: false } as const
          const [run, executions] = await Promise.all([
            queryClient.query(query.get.queryOptions({ input, meta, staleTime: 0 })),
            queryClient.query(query.nodeExecutions.get.queryOptions({ input, meta, staleTime: 0 })),
          ])
          return { run, executions: executions.data }
        },
        retry: false,
        refetchInterval: POLL_INTERVAL,
        gcTime: 0,
        meta: { errorToast: false },
      })
      let previous: RunSnapshot | undefined
      stopObserving = observer.subscribe(({ data }) => {
        if (!data || data === previous || activeRunId !== runId) return
        previous = data
        const { run, executions } = data
        const humanInputWait = applySnapshot(run, executions)
        snapshot(run, executions)
        if (humanInputWait) {
          stop()
          resumeHumanInput(runId)
        } else if (run.status && !activeStatuses.includes(run.status)) {
          stop()
          complete(run)
        }
      })
    }

    const synchronize = () => {
      const result = workflowStore.getState().workflowRunningData?.result
      if (result?.id && result.id === ignoredRunId) return
      if (result && result.id === activeRunId && activeStatuses.includes(result.status)) return
      stop()
      if (
        result?.id &&
        result.external_wait &&
        !result.human_input_wait &&
        activeStatuses.includes(result.status)
      )
        observe(result.id)
    }
    discardRef.current = () => {
      ignoredRunId = workflowStore.getState().workflowRunningData?.result.id
      stop()
    }
    const unsubscribe = workflowStore.subscribe(synchronize)
    synchronize()
    return () => {
      stop()
      unsubscribe()
      discardRef.current = () => {}
    }
  }, [appId, flowStore, queryClient, setNodes, settleCanvas, workflowStore])
  return useCallback(() => discardRef.current(), [])
}
