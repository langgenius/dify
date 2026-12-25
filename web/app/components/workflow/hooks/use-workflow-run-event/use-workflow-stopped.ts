import type { NodeRunningStatus } from '@/app/components/workflow/types'
import { produce } from 'immer'
import { useCallback } from 'react'
import { useStoreApi } from 'reactflow'
import { useWorkflowStore } from '@/app/components/workflow/store/workflow'
import { WorkflowRunningStatus } from '@/app/components/workflow/types'
import { isActiveRunStatus, settleActiveTraces } from '@/utils/workflow-run-status'
import { useCollaborativeWorkflow } from '../use-collaborative-workflow'

// A workflow may terminate without a corresponding node_finished for each active branch.
export function useSettleWorkflowCanvas() {
  const store = useStoreApi()
  const collaborativeWorkflow = useCollaborativeWorkflow()
  return useCallback(
    (status: NodeRunningStatus, nodeStatuses?: Map<string, string>) => {
      const { getNodes, edges } = store.getState()
      collaborativeWorkflow.setNodes(
        produce(getNodes(), (draft) => {
          for (const node of draft) {
            if (
              isActiveRunStatus(node.data._runningStatus) ||
              nodeStatuses?.get(node.id) === status
            )
              node.data._runningStatus = status
            node.data._waitingRun = false
          }
        }),
        false,
      )
      collaborativeWorkflow.setEdges(
        produce(edges, (draft) => {
          for (const edge of draft) {
            if (!edge.data) continue
            if (isActiveRunStatus(edge.data._sourceRunningStatus))
              edge.data._sourceRunningStatus = status
            if (isActiveRunStatus(edge.data._targetRunningStatus))
              edge.data._targetRunningStatus = status
            edge.data._waitingRun = false
          }
        }),
        false,
      )
    },
    [collaborativeWorkflow, store],
  )
}

export function useWorkflowStopped() {
  const workflowStore = useWorkflowStore()
  const settleCanvas = useSettleWorkflowCanvas()
  const handleWorkflowStopped = useCallback(
    (confirmed: boolean) => {
      const { workflowRunningData, setWorkflowRunningData } = workflowStore.getState()
      if (!workflowRunningData || !isActiveRunStatus(workflowRunningData.result.status)) return
      const status = confirmed
        ? WorkflowRunningStatus.Stopped
        : WorkflowRunningStatus.StopUnconfirmed
      const next = produce(workflowRunningData, (draft) => {
        draft.result.status = status
        draft.result.external_wait = false
        draft.result.human_input_wait = false
        settleActiveTraces(draft.tracing, confirmed)
      })
      setWorkflowRunningData(next)
      const statuses = new Map(next.tracing?.map((trace) => [trace.node_id, trace.status]))
      settleCanvas(status, statuses)
    },
    [workflowStore, settleCanvas],
  )
  return { handleWorkflowStopped, settleCanvas }
}
