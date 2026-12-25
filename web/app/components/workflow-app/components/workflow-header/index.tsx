import type { HeaderProps } from '@/app/components/workflow/header'
import { useQueryClient } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { memo, useCallback, useMemo } from 'react'
import { useWorkflowAppSelector as useStore } from '@/app/components/workflow-app/store/workflow'
import { editorResourceAtom, isChatflowAtom } from '@/app/components/workflow/editor-resource/state'
import Header from '@/app/components/workflow/header'
import { workflowVersionHistoryKey } from '@/service/workflow-queries'
import { BatchModelReplacement } from './batch-model-replacement'
import ChatVariableTrigger from './chat-variable-trigger'
import FeaturesTrigger from './features-trigger'

const WorkflowHeader = () => {
  const setMessageLogItem = useStore((state) => state.setMessageLogItem)
  const queryClient = useQueryClient()
  const resource = useAtomValue(editorResourceAtom)
  const resetWorkflowVersionHistory = useCallback(
    () => queryClient.resetQueries({ queryKey: workflowVersionHistoryKey(resource) }),
    [queryClient, resource],
  )
  const isChatflow = useAtomValue(isChatflowAtom)

  const handleClearLogAndMessageModal = useCallback(() => {
    setMessageLogItem(undefined)
  }, [setMessageLogItem])

  const viewHistoryProps = useMemo(() => {
    return {
      onClearLogAndMessageModal: handleClearLogAndMessageModal,
    }
  }, [handleClearLogAndMessageModal])

  const headerProps: HeaderProps = useMemo(() => {
    return {
      normal: {
        components: {
          middle: (
            <>
              <BatchModelReplacement />
              <FeaturesTrigger />
            </>
          ),
          chatVariableTrigger: <ChatVariableTrigger />,
        },
        runAndHistoryProps: {
          showRunButton: !isChatflow,
          showPreviewButton: isChatflow,
          viewHistoryProps,
        },
      },
      viewHistory: {
        viewHistoryProps,
      },
      restoring: {
        onRestoreSettled: resetWorkflowVersionHistory,
      },
    }
  }, [resetWorkflowVersionHistory, isChatflow, viewHistoryProps])
  return <Header {...headerProps} />
}

export default memo(WorkflowHeader)
