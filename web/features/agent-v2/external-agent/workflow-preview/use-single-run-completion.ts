import type { WorkflowRunNodeExecutionResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { EditorResource } from '@/app/components/workflow/editor-resource/resource'
import type { NodeTracing } from '@/types/workflow'
import { QueryObserver, useQueryClient } from '@tanstack/react-query'
import { useEffect, useEffectEvent } from 'react'
import { useCollaborativeWorkflow } from '@/app/components/workflow/hooks/use-collaborative-workflow'
import { useNodeDataUpdate } from '@/app/components/workflow/hooks/use-node-data-update'
import { getExternalAgentInvocationId } from '@/app/components/workflow/nodes/agent-v2/execution'
import { useWorkflowStore } from '@/app/components/workflow/store/workflow'
import { NodeRunningStatus } from '@/app/components/workflow/types'
import { getHttpErrorStatus } from '@/service/http-error'
import { lastRunQueryOptions } from '@/service/workflow-queries'
import { isExternalAgentWorkflowPreviewData } from './types'

const POLL_INTERVAL = 1_500
const MAX_MISMATCHED_READS = 4

const isInaccessible = (error: unknown) => [401, 403, 410].includes(getHttpErrorStatus(error) ?? 0)
const isTerminal = (status: string | null | undefined): status is NodeRunningStatus =>
  status === NodeRunningStatus.Succeeded ||
  status === NodeRunningStatus.Failed ||
  status === NodeRunningStatus.Stopped ||
  status === NodeRunningStatus.Exception

export function useExternalAgentSingleRunCompletion({
  resource,
  nodeId,
  bindingEpoch,
  executionId,
  createdAt,
  onCompleted,
}: {
  resource: EditorResource
  nodeId: string
  bindingEpoch?: string | null
  executionId?: string
  createdAt?: number
  onCompleted: (result: NodeTracing) => Promise<void>
}) {
  const queryClient = useQueryClient()
  const collaborativeWorkflow = useCollaborativeWorkflow()
  const workflowStore = useWorkflowStore()
  const { handleNodeDataUpdate } = useNodeDataUpdate()

  const onSnapshot = useEffectEvent(
    (result: WorkflowRunNodeExecutionResponse | null | undefined, superseded: boolean) => {
      const completed =
        !!result &&
        result.id === executionId &&
        getExternalAgentInvocationId(result) &&
        isTerminal(result.status)
      if (!superseded && !completed) return false

      const node = collaborativeWorkflow.getState().nodes.find((node) => node.id === nodeId)
      if (
        !node ||
        !isExternalAgentWorkflowPreviewData(node.data) ||
        node.data._externalSingleRunExecutionId !== executionId
      )
        return true

      handleNodeDataUpdate({
        id: nodeId,
        data: {
          _externalSingleRunExecutionId: undefined,
          _externalSingleRunCreatedAt: undefined,
          _singleRunningStatus: completed ? result?.status : undefined,
        },
      })
      if (completed) {
        void onCompleted(result as NodeTracing)
      } else {
        const { nodesWithInspectVars, setNodesWithInspectVars } = workflowStore.getState()
        setNodesWithInspectVars(
          nodesWithInspectVars.map((item) =>
            item.nodeId === nodeId ? { ...item, isSingRunRunning: false } : item,
          ),
        )
      }
      return true
    },
  )

  useEffect(() => {
    if (!executionId || resource.kind !== 'app') return

    const options = lastRunQueryOptions(resource, nodeId, bindingEpoch)
    let lastUpdateCount = queryClient.getQueryState(options.queryKey)?.dataUpdateCount ?? 0
    let seenExecution = false
    let mismatchedReads = 0
    const observer = new QueryObserver(queryClient, {
      ...options,
      refetchInterval: (query) => (isInaccessible(query.state.error) ? false : POLL_INTERVAL),
    })
    const consume = () => {
      const { data, error } = observer.getCurrentResult()
      const { dataUpdateCount } = observer.getCurrentQuery().state
      const isNewRead = dataUpdateCount > lastUpdateCount
      lastUpdateCount = dataUpdateCount
      if (data?.id === executionId) {
        seenExecution = true
        mismatchedReads = 0
      } else if (isNewRead) mismatchedReads++

      // The endpoint returns only the latest run. Older cached results do not supplant an
      // accepted run, but a newer execution must release the stale pending state.
      const superseded =
        isInaccessible(error) ||
        (isNewRead &&
          data?.id !== executionId &&
          (seenExecution ||
            (data?.created_at != null && createdAt != null && data.created_at > createdAt) ||
            mismatchedReads >= MAX_MISMATCHED_READS))
      if (onSnapshot(data, superseded)) observer.destroy()
    }
    const unsubscribe = observer.subscribe(consume)
    consume()
    return unsubscribe
  }, [bindingEpoch, createdAt, executionId, nodeId, queryClient, resource])
}
