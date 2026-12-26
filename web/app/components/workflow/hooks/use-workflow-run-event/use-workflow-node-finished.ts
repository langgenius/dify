import type { NodeFinishedResponse } from '@/types/workflow'
import { produce } from 'immer'
import { useCallback } from 'react'
import { useStoreApi } from 'reactflow'
import { ErrorHandleTypeEnum } from '@/app/components/workflow/nodes/_base/components/error-handle/types'
import { hasAgentV2OutputRoutes } from '@/app/components/workflow/nodes/agent-v2/types'
import { HUMAN_INPUT_TIMEOUT_HANDLE } from '@/app/components/workflow/nodes/human-input/shared/constants'
import { finishNodeTrace } from '@/app/components/workflow/run/utils/update-tracing'
import { useWorkflowStore } from '@/app/components/workflow/store/workflow'
import { BlockEnum, NodeRunningStatus } from '@/app/components/workflow/types'
import { useCollaborativeWorkflow } from '../use-collaborative-workflow'

export const useWorkflowNodeFinished = () => {
  const store = useStoreApi()
  const collaborativeWorkflow = useCollaborativeWorkflow()
  const workflowStore = useWorkflowStore()

  const handleWorkflowNodeFinished = useCallback(
    (params: NodeFinishedResponse) => {
      const { data } = params
      const { workflowRunningData, setWorkflowRunningData } = workflowStore.getState()
      const { getNodes, edges } = store.getState()
      const nodes = getNodes()
      setWorkflowRunningData(
        produce(workflowRunningData!, (draft) => {
          finishNodeTrace(draft.tracing!, data)
        }),
      )

      const newNodes = produce(nodes, (draft) => {
        const currentNode = draft.find((node) => node.id === data.node_id)!
        currentNode.data._runningStatus = data.status
        if (data.status === NodeRunningStatus.Exception) {
          if (data.execution_metadata?.error_strategy === ErrorHandleTypeEnum.failBranch)
            currentNode.data._runningBranchId = ErrorHandleTypeEnum.failBranch
        } else {
          if (data.node_type === BlockEnum.IfElse)
            currentNode.data._runningBranchId = data?.outputs?.selected_case_id

          if (data.node_type === BlockEnum.QuestionClassifier)
            currentNode.data._runningBranchId = data?.outputs?.class_id
          if (
            hasAgentV2OutputRoutes(currentNode.data) &&
            data.status === NodeRunningStatus.Succeeded
          )
            currentNode.data._runningBranchId = data.outputs?.switch
          if (data.node_type === BlockEnum.HumanInput) {
            const actionId = data.outputs?.__action_id
            currentNode.data._runningBranchId =
              data.status === NodeRunningStatus.Succeeded && actionId === ''
                ? HUMAN_INPUT_TIMEOUT_HANDLE
                : actionId
          }
        }
      })
      collaborativeWorkflow.setNodes(newNodes, false)
      const newEdges = produce(edges, (draft) => {
        const incomeEdges = draft.filter((edge) => {
          return edge.target === data.node_id
        })
        incomeEdges.forEach((edge) => {
          edge.data = {
            ...edge.data,
            _targetRunningStatus: data.status,
          }
        })
      })
      collaborativeWorkflow.setEdges(newEdges, false)
    },
    [collaborativeWorkflow, store, workflowStore],
  )

  return {
    handleWorkflowNodeFinished,
  }
}
