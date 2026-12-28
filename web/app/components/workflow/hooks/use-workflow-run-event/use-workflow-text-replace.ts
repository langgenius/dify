import type { TextReplaceResponse } from '@/types/workflow'
import { produce } from 'immer'
import { useCallback } from 'react'
import { useWorkflowStore } from '@/app/components/workflow/store/workflow'

export const useWorkflowTextReplace = () => {
  const workflowStore = useWorkflowStore()

  const handleWorkflowTextReplace = useCallback(
    (params: TextReplaceResponse | { answer: string }) => {
      const text = 'answer' in params ? params.answer : params.data.text
      const { workflowRunningData, setWorkflowRunningData } = workflowStore.getState()
      setWorkflowRunningData(
        produce(workflowRunningData!, (draft) => {
          draft.resultText = text
          draft.resultTextSelectorKey = undefined
        }),
      )
    },
    [workflowStore],
  )

  return {
    handleWorkflowTextReplace,
  }
}
