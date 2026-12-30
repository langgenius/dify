import type { KeyboardEvent, RefObject } from 'react'
import type { WorkflowCanvasHotkeyId } from './definitions'
import type { WorkflowShortcutHandlers } from './dispatch-workflow-shortcut'
import { useKeyHold } from '@tanstack/react-hotkeys'
import { useEffect, useEffectEvent, useRef } from 'react'
import { useReactFlow } from 'reactflow'
import { collaborationManager } from '../collaboration/core/collaboration-manager'
import { useEdgesInteractions } from '../hooks/use-edges-interactions'
import { useNodesInteractions } from '../hooks/use-nodes-interactions'
import { useNodesSyncDraft } from '../hooks/use-nodes-sync-draft'
import { useNodesReadOnly } from '../hooks/use-workflow'
import { useWorkflowOrganize } from '../hooks/use-workflow-organize'
import { useWorkflowMoveMode } from '../hooks/use-workflow-panel-interactions'
import { useStore } from '../store/workflow'
import { WORKFLOW_CANVAS_SHORTCUTS } from './definitions'
import { dispatchWorkflowShortcut, useWorkflowShortcutPlatform } from './dispatch-workflow-shortcut'

export const useWorkflowHotkeys = (
  target: RefObject<HTMLDivElement | null>,
  canvasHasFocus: boolean,
): ((event: KeyboardEvent<HTMLDivElement>) => void) => {
  const {
    handleNodesCopy,
    handleNodesPaste,
    handleNodesDuplicate,
    handleNodesDelete,
    handleHistoryBack,
    handleHistoryForward,
    dimOtherNodes,
    undimAllNodes,
  } = useNodesInteractions()
  const { handleSyncWorkflowDraft } = useNodesSyncDraft()
  const { handleEdgeDelete } = useEdgesInteractions()
  const showDebugAndPreviewPanel = useStore((s) => s.showDebugAndPreviewPanel)
  const {
    handleModeHand,
    handleModePointer,
    handleModeComment,
    canUseCommentMode,
    moveModeReadOnly,
  } = useWorkflowMoveMode()
  const { handleLayout } = useWorkflowOrganize()
  const { nodesReadOnly } = useNodesReadOnly()
  const platform = useWorkflowShortcutPlatform()

  const { zoomTo, getZoom, fitView, getNodes } = useReactFlow()
  const isShiftHeld = useKeyHold(WORKFLOW_CANVAS_SHORTCUTS['workflow.dim-other-nodes'].holdKey)
  const shiftDimmedRef = useRef(false)
  const undimAllNodesOnUnmount = useEffectEvent(undimAllNodes)

  function constrainedZoomOut() {
    const currentZoom = getZoom()
    const newZoom = Math.max(currentZoom - 0.1, 0.25)
    zoomTo(newZoom)
  }

  function constrainedZoomIn() {
    const currentZoom = getZoom()
    const newZoom = Math.min(currentZoom + 0.1, 2)
    zoomTo(newZoom)
  }

  function shouldHandleCopy() {
    if (getNodes().some((node) => node.data._isBundled)) return true

    const selection = document.getSelection()
    return !selection || selection.isCollapsed || !selection.rangeCount
  }

  const handlers = {
    'workflow.save-draft': {
      handler: () => {
        handleSyncWorkflowDraft()
      },
      enabled: !nodesReadOnly,
    },
    'workflow.delete': {
      handler: () => {
        target.current?.focus({ preventScroll: true })
        handleNodesDelete()
        handleEdgeDelete()
      },
      enabled: !nodesReadOnly,
    },
    'workflow.copy': {
      handler: () => {
        handleNodesCopy()
      },
      shouldHandle: shouldHandleCopy,
      enabled: !nodesReadOnly && !showDebugAndPreviewPanel,
    },
    'workflow.paste': {
      handler: () => {
        handleNodesPaste()
      },
      enabled: !nodesReadOnly && !showDebugAndPreviewPanel,
    },
    'workflow.duplicate': {
      handler: () => {
        handleNodesDuplicate()
      },
      enabled: !nodesReadOnly,
    },
    'workflow.undo': {
      handler: () => {
        target.current?.focus({ preventScroll: true })
        handleHistoryBack()
      },
      enabled: !nodesReadOnly && !showDebugAndPreviewPanel,
    },
    'workflow.redo': {
      handler: () => {
        target.current?.focus({ preventScroll: true })
        handleHistoryForward()
      },
      enabled: !nodesReadOnly && !showDebugAndPreviewPanel,
    },
    'workflow.hand-mode': {
      handler: () => {
        handleModeHand()
      },
      enabled: !moveModeReadOnly,
    },
    'workflow.pointer-mode': {
      handler: () => {
        handleModePointer()
      },
      enabled: !moveModeReadOnly,
    },
    'workflow.comment-mode': {
      handler: () => {
        handleModeComment()
      },
      enabled: canUseCommentMode,
    },
    'workflow.organize': {
      handler: () => {
        handleLayout()
      },
      enabled: !nodesReadOnly,
    },
    'workflow.zoom-to-fit': () => {
      fitView()
      handleSyncWorkflowDraft()
    },
    'workflow.zoom-to-100': () => {
      zoomTo(1)
      handleSyncWorkflowDraft()
    },
    'workflow.zoom-to-50': () => {
      zoomTo(0.5)
      handleSyncWorkflowDraft()
    },
    'workflow.zoom-out': () => {
      constrainedZoomOut()
      handleSyncWorkflowDraft()
    },
    'workflow.zoom-in': () => {
      constrainedZoomIn()
      handleSyncWorkflowDraft()
    },
    'workflow.download-import-log': () => {
      collaborationManager.downloadGraphImportLog()
    },
  } satisfies WorkflowShortcutHandlers<WorkflowCanvasHotkeyId>

  useEffect(() => {
    if (isShiftHeld && canvasHasFocus) {
      if (shiftDimmedRef.current) return

      shiftDimmedRef.current = true
      dimOtherNodes()
      return
    }

    if (!shiftDimmedRef.current) return

    shiftDimmedRef.current = false
    undimAllNodes()
  }, [canvasHasFocus, dimOtherNodes, isShiftHeld, undimAllNodes])

  useEffect(() => {
    return () => {
      if (shiftDimmedRef.current) undimAllNodesOnUnmount()
    }
  }, [])

  return (event: KeyboardEvent<HTMLDivElement>) => {
    dispatchWorkflowShortcut(event, handlers, {
      container: target.current,
      platform,
    })
  }
}
