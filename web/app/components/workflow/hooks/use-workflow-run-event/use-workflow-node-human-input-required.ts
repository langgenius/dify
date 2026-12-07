import type { HumanInputRequiredResponse } from '@/types/workflow'
import { produce } from 'immer'
import { useCallback } from 'react'
import { useStoreApi } from 'reactflow'
import { updatePendingHumanInputForm } from '@/app/components/base/chat/chat/answer/human-input-content/form-state'
import { pauseHumanInputTrace } from '@/app/components/workflow/run/utils/update-tracing'
import { useWorkflowStore } from '@/app/components/workflow/store/workflow'
import { NodeRunningStatus } from '@/app/components/workflow/types'
import { useCollaborativeWorkflow } from '../use-collaborative-workflow'

export const useWorkflowNodeHumanInputRequired = () => {
  const store = useStoreApi()
  const collaborativeWorkflow = useCollaborativeWorkflow()
  const workflowStore = useWorkflowStore()

  // Notice: Human input required !== Workflow Paused
  const handleWorkflowNodeHumanInputRequired = useCallback(
    (params: HumanInputRequiredResponse) => {
      const { data } = params
      const { workflowRunningData, setWorkflowRunningData } = workflowStore.getState()

      const newWorkflowRunningData = produce(workflowRunningData!, (draft) => {
        updatePendingHumanInputForm(draft, data)
        pauseHumanInputTrace(draft.tracing!, data)
      })
      setWorkflowRunningData(newWorkflowRunningData)

      const { getNodes } = store.getState()
      const nodes = getNodes()
      const currentNodeIndex = nodes.findIndex((node) => node.id === data.node_id)
      const newNodes = produce(nodes, (draft) => {
        draft[currentNodeIndex]!.data._runningStatus = NodeRunningStatus.Paused
      })
      collaborativeWorkflow.setNodes(newNodes, false)
    },
    [collaborativeWorkflow, store, workflowStore],
  )

  return {
    handleWorkflowNodeHumanInputRequired,
  }
}
