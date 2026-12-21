import { produce } from 'immer'
import { useCallback } from 'react'
import { useWorkflowStore } from '@/app/components/workflow/store/workflow'
import { NodeRunningStatus, WorkflowRunningStatus } from '@/app/components/workflow/types'
import { isStreamAbortError } from '@/service/event-stream'
import { useSettleWorkflowCanvas } from './use-workflow-stopped'

export const useWorkflowFailed = () => {
  const settleCanvas = useSettleWorkflowCanvas()
  const workflowStore = useWorkflowStore()

  const handleWorkflowFailed = useCallback(
    (error?: string) => {
      const { workflowRunningData, setWorkflowRunningData } = workflowStore.getState()
      if (!workflowRunningData) return
      if (
        workflowRunningData.result.status === WorkflowRunningStatus.Succeeded ||
        workflowRunningData.result.status === WorkflowRunningStatus.Stopped ||
        (workflowRunningData.result.status === WorkflowRunningStatus.StopUnconfirmed &&
          isStreamAbortError(error))
      )
        return

      if (workflowRunningData.result.status === WorkflowRunningStatus.Failed) {
        if (!error || workflowRunningData.result.error) return

        setWorkflowRunningData(
          produce(workflowRunningData, (draft) => {
            draft.result.error = error
          }),
        )
        return
      }

      setWorkflowRunningData(
        produce(workflowRunningData, (draft) => {
          draft.result = {
            ...draft.result,
            status: WorkflowRunningStatus.Failed,
            error,
          }
          draft.tracing?.forEach((trace) => {
            if (
              trace.status === NodeRunningStatus.Running ||
              trace.status === NodeRunningStatus.StopUnconfirmed
            )
              trace.status = NodeRunningStatus.Failed
          })
        }),
      )

      settleCanvas(NodeRunningStatus.Failed)
    },
    [settleCanvas, workflowStore],
  )

  return {
    handleWorkflowFailed,
  }
}
