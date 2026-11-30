import type { WorkflowRunNodeExecutionResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { EditorResource } from '@/app/components/workflow/editor-resource/resource'
import type { NodeTracing } from '@/types/workflow'
import { QueryObserver, useQueryClient } from '@tanstack/react-query'
import { useEffect, useEffectEvent } from 'react'
import { useCollaborativeWorkflow } from '@/app/components/workflow/hooks/use-collaborative-workflow'
import { useNodeDataUpdate } from '@/app/components/workflow/hooks/use-node-data-update'
import { getExternalAgentInvocationId } from '@/app/components/workflow/nodes/agent-v2/execution'
import { NodeRunningStatus } from '@/app/components/workflow/types'
import { lastRunQueryOptions } from '@/service/workflow-queries'
import { isExternalAgentWorkflowPreviewData } from './types'

export function useExternalAgentSingleRunCompletion({
  resource,
  nodeId,
  executionId,
  onCompleted,
}: {
  resource: EditorResource
  nodeId: string
  executionId?: string
  onCompleted: (result: NodeTracing) => Promise<void>
}) {
  const queryClient = useQueryClient()
  const collaborativeWorkflow = useCollaborativeWorkflow()
  const { handleNodeDataUpdate } = useNodeDataUpdate()

  const onSnapshot = useEffectEvent(
    (result: WorkflowRunNodeExecutionResponse | null | undefined) => {
      if (!result || result.id !== executionId || !getExternalAgentInvocationId(result)) return
      const status = result.status as NodeRunningStatus
      if (
        status !== NodeRunningStatus.Succeeded &&
        status !== NodeRunningStatus.Failed &&
        status !== NodeRunningStatus.Stopped &&
        status !== NodeRunningStatus.Exception
      )
        return

      const node = collaborativeWorkflow.getState().nodes.find((node) => node.id === nodeId)
      if (
        !node ||
        !isExternalAgentWorkflowPreviewData(node.data) ||
        node.data._externalSingleRunExecutionId !== executionId
      )
        return

      handleNodeDataUpdate({
        id: nodeId,
        data: { _externalSingleRunExecutionId: undefined, _singleRunningStatus: status },
      })
      void onCompleted(result as NodeTracing)
    },
  )

  useEffect(() => {
    if (!executionId || resource.kind !== 'app') return

    const observer = new QueryObserver(
      queryClient,
      lastRunQueryOptions(resource, nodeId, executionId),
    )
    const unsubscribe = observer.subscribe(({ data }) => onSnapshot(data))
    onSnapshot(observer.getCurrentResult().data)
    return unsubscribe
  }, [executionId, nodeId, queryClient, resource])
}
