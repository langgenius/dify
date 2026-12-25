import type { WorkflowFinishedResponse } from '@/types/workflow'
import { produce } from 'immer'
import { useCallback } from 'react'
import { getFilesInLogs } from '@/app/components/base/file-uploader/utils'
import { useWorkflowStore } from '@/app/components/workflow/store/workflow'
import { WorkflowRunningStatus } from '@/app/components/workflow/types'
import { isActiveRunStatus } from '@/utils/workflow-run-status'
import { useWorkflowStopped } from './use-workflow-stopped'

export const useWorkflowFinished = () => {
  const workflowStore = useWorkflowStore()
  const { handleWorkflowStopped, settleCanvas } = useWorkflowStopped()

  const handleWorkflowFinished = useCallback(
    (
      params:
        | WorkflowFinishedResponse
        | { data: Pick<WorkflowFinishedResponse['data'], 'id' | 'status' | 'outputs'> },
    ) => {
      const { data } = params
      const stopped = data.status === WorkflowRunningStatus.Stopped
      if (stopped) handleWorkflowStopped(true)
      const { workflowRunningData, setWorkflowRunningData } = workflowStore.getState()

      const nodeStatus =
        data.status === WorkflowRunningStatus.Failed ||
        data.status === WorkflowRunningStatus.Succeeded
          ? data.status
          : undefined
      const settleRemaining =
        nodeStatus && workflowRunningData?.tracing?.some((trace) => isActiveRunStatus(trace.status))

      const isStringOutput =
        data.outputs &&
        Object.keys(data.outputs).length === 1 &&
        typeof data.outputs[Object.keys(data.outputs)[0]!] === 'string'

      setWorkflowRunningData(
        produce(workflowRunningData!, (draft) => {
          draft.result = {
            ...draft.result,
            ...data,
            files: getFilesInLogs(data.outputs),
          } as any
          if (settleRemaining) {
            for (const trace of draft.tracing ?? []) {
              if (isActiveRunStatus(trace.status)) trace.status = nodeStatus
            }
          }
          if (isStringOutput && !(stopped && draft.resultText)) {
            draft.resultTabActive = true
            draft.resultText = data.outputs[Object.keys(data.outputs)[0]!]
          }
        }),
      )
      if (settleRemaining) settleCanvas(nodeStatus)
    },
    [handleWorkflowStopped, settleCanvas, workflowStore],
  )

  return {
    handleWorkflowFinished,
    handleWorkflowStopped,
  }
}
