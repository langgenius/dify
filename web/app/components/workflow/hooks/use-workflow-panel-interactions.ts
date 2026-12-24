import { useAtomValue } from 'jotai'
import { useCallback } from 'react'
import { editorCollaborationEnabledAtom } from '../editor-resource/state'
import { useStore, useWorkflowStore } from '../store/workflow'
import { ControlMode, WorkflowRunningStatus } from '../types'
import { useEdgesInteractionsWithoutSync } from './use-edges-interactions-without-sync'
import { useNodesInteractionsWithoutSync } from './use-nodes-interactions-without-sync'
import { useSelectionInteractions } from './use-selection-interactions'
import { useNodesReadOnly } from './use-workflow'

export const useWorkflowInteractions = () => {
  const workflowStore = useWorkflowStore()
  const { handleNodeCancelRunningStatus } = useNodesInteractionsWithoutSync()
  const { handleEdgeCancelRunningStatus } = useEdgesInteractionsWithoutSync()

  const handleCancelDebugAndPreviewPanel = useCallback(() => {
    // Explicitly closing the preview discards its run, even if the editor stays mounted.
    workflowStore.getState().debugPreviewController.abort()
    workflowStore.setState({
      debugPreviewController: new AbortController(),
      showDebugAndPreviewPanel: false,
      workflowRunningData: undefined,
      isListening: false,
      listeningTriggerType: null,
      listeningTriggerNodeId: null,
      listeningTriggerNodeIds: [],
      listeningTriggerIsAll: false,
    })
    handleNodeCancelRunningStatus()
    handleEdgeCancelRunningStatus()
  }, [workflowStore, handleNodeCancelRunningStatus, handleEdgeCancelRunningStatus])

  return {
    handleCancelDebugAndPreviewPanel,
  }
}

export const useWorkflowMoveMode = () => {
  const workflowStore = useWorkflowStore()
  const setControlMode = useStore((s) => s.setControlMode)
  const workflowRunningData = useStore((s) => s.workflowRunningData)
  const historyWorkflowData = useStore((s) => s.historyWorkflowData)
  const isRestoring = useStore((s) => s.isRestoring)
  const { nodesReadOnly, getNodesReadOnly } = useNodesReadOnly()
  const viewportInteractiveWhileReadOnly = useStore(
    (state) => state.viewportInteractiveWhileReadOnly,
  )
  const moveModeReadOnly = nodesReadOnly && !viewportInteractiveWhileReadOnly
  const { handleSelectionCancel } = useSelectionInteractions()
  const isCommentModeAvailable = useAtomValue(editorCollaborationEnabledAtom)
  const isCommentModeOperationBlocked = !!(
    workflowRunningData?.result.status === WorkflowRunningStatus.Running ||
    workflowRunningData?.result.status === WorkflowRunningStatus.Paused ||
    historyWorkflowData ||
    isRestoring
  )
  const canUseCommentMode = !!(!isCommentModeOperationBlocked && isCommentModeAvailable)

  const handleModePointer = useCallback(() => {
    if (getNodesReadOnly() && !workflowStore.getState().viewportInteractiveWhileReadOnly) return

    setControlMode(ControlMode.Pointer)
  }, [getNodesReadOnly, setControlMode, workflowStore])

  const handleModeHand = useCallback(() => {
    if (getNodesReadOnly() && !workflowStore.getState().viewportInteractiveWhileReadOnly) return

    setControlMode(ControlMode.Hand)
    handleSelectionCancel()
  }, [getNodesReadOnly, handleSelectionCancel, setControlMode, workflowStore])

  const handleModeComment = useCallback(() => {
    if (!canUseCommentMode) return

    setControlMode(ControlMode.Comment)
    handleSelectionCancel()
  }, [canUseCommentMode, handleSelectionCancel, setControlMode])

  return {
    handleModePointer,
    handleModeHand,
    handleModeComment,
    isCommentModeAvailable,
    canUseCommentMode,
    moveModeReadOnly,
  }
}
