import type { HotkeyCallback, UseHotkeyDefinition, UseHotkeyOptions } from '@tanstack/react-hotkeys'
import type { RefObject } from 'react'
import type {
  WorkflowCanvasHotkeyDefinition,
  WorkflowCanvasHotkeyId,
  WorkflowCanvasHotkeyMeta,
} from './definitions'
import { useHotkeys, useKeyHold } from '@tanstack/react-hotkeys'
import { useEffect, useEffectEvent, useRef } from 'react'
import { useReactFlow } from 'reactflow'
import { collaborationManager } from '../collaboration/core/collaboration-manager'
import { useEdgesInteractions } from '../hooks/use-edges-interactions'
import { useNodesInteractions } from '../hooks/use-nodes-interactions'
import { useNodesSyncDraft } from '../hooks/use-nodes-sync-draft'
import { useNodesReadOnly } from '../hooks/use-workflow'
import { useWorkflowOrganize } from '../hooks/use-workflow-organize'
import { useWorkflowMoveMode } from '../hooks/use-workflow-panel-interactions'
import { useWorkflowViewport } from '../hooks/use-workflow-viewport'
import { useStore } from '../store/workflow'
import { WORKFLOW_CANVAS_SHORTCUTS } from './definitions'

const workflowHotkeyOptions = {
  ignoreInputs: true,
  preventDefault: false,
  stopPropagation: false,
} satisfies UseHotkeyOptions

type WorkflowHotkeyOptions = {
  enabled?: boolean
  allowRepeat?: boolean
  shouldHandle?: () => boolean
}

const toHotkeyDefinitions = (
  id: WorkflowCanvasHotkeyId,
  shortcut: WorkflowCanvasHotkeyDefinition,
  callback: HotkeyCallback,
  target: RefObject<HTMLDivElement | null>,
  options?: WorkflowHotkeyOptions,
): UseHotkeyDefinition[] => {
  const { allowRepeat = false, shouldHandle, ...registrationOptions } = options ?? {}
  return shortcut.hotkeys.map((hotkey) => ({
    hotkey,
    callback: (event, context) => {
      if (
        event.defaultPrevented ||
        event.isComposing ||
        !(event.target instanceof Node) ||
        !target.current?.contains(event.target) ||
        (shouldHandle && !shouldHandle())
      )
        return
      event.preventDefault()
      event.stopPropagation()
      if (event.repeat && !allowRepeat) return
      callback(event, context)
    },
    options: {
      ...registrationOptions,
      meta: {
        id,
        name: shortcut.name,
        description: shortcut.description,
      } satisfies WorkflowCanvasHotkeyMeta,
    },
  }))
}

export const useWorkflowHotkeys = (
  target: RefObject<HTMLDivElement | null>,
  canvasHasFocus: boolean,
): void => {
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
  const { handleViewportUserInteraction } = useWorkflowViewport()

  const { zoomTo, getZoom, fitView, getNodes } = useReactFlow()
  const isShiftHeld = useKeyHold(WORKFLOW_CANVAS_SHORTCUTS['workflow.dim-other-nodes'].holdKey)
  const shiftDimmedRef = useRef(false)
  const undimAllNodesOnUnmount = useEffectEvent(undimAllNodes)

  function constrainedZoomOut() {
    handleViewportUserInteraction()
    const currentZoom = getZoom()
    const newZoom = Math.max(currentZoom - 0.1, 0.25)
    zoomTo(newZoom)
  }

  function constrainedZoomIn() {
    handleViewportUserInteraction()
    const currentZoom = getZoom()
    const newZoom = Math.min(currentZoom + 0.1, 2)
    zoomTo(newZoom)
  }

  function shouldHandleCopy() {
    if (getNodes().some((node) => node.data._isBundled)) return true

    const selection = document.getSelection()
    return !selection || selection.isCollapsed || !selection.rangeCount
  }

  const bind = (
    id: WorkflowCanvasHotkeyId,
    callback: HotkeyCallback,
    options?: WorkflowHotkeyOptions,
  ) => toHotkeyDefinitions(id, WORKFLOW_CANVAS_SHORTCUTS[id], callback, target, options)

  const hotkeys: UseHotkeyDefinition[] = [
    ...bind(
      'workflow.save-draft',
      () => {
        void handleSyncWorkflowDraft()
      },
      { enabled: !nodesReadOnly },
    ),
    ...bind(
      'workflow.delete',
      () => {
        target.current?.focus({ preventScroll: true })
        handleNodesDelete()
        handleEdgeDelete()
      },
      { enabled: !nodesReadOnly },
    ),
    ...bind('workflow.copy', () => handleNodesCopy(), {
      shouldHandle: shouldHandleCopy,
      enabled: !nodesReadOnly && !showDebugAndPreviewPanel,
    }),
    ...bind(
      'workflow.paste',
      () => {
        void handleNodesPaste()
      },
      {
        enabled: !nodesReadOnly && !showDebugAndPreviewPanel,
      },
    ),
    ...bind(
      'workflow.duplicate',
      () => {
        handleNodesDuplicate()
      },
      { enabled: !nodesReadOnly },
    ),
    ...bind(
      'workflow.undo',
      () => {
        target.current?.focus({ preventScroll: true })
        handleHistoryBack()
      },
      {
        enabled: !nodesReadOnly && !showDebugAndPreviewPanel,
      },
    ),
    ...bind(
      'workflow.redo',
      () => {
        target.current?.focus({ preventScroll: true })
        handleHistoryForward()
      },
      {
        enabled: !nodesReadOnly && !showDebugAndPreviewPanel,
      },
    ),
    ...bind(
      'workflow.hand-mode',
      () => {
        handleModeHand()
      },
      { enabled: !moveModeReadOnly },
    ),
    ...bind(
      'workflow.pointer-mode',
      () => {
        handleModePointer()
      },
      { enabled: !moveModeReadOnly },
    ),
    ...bind(
      'workflow.comment-mode',
      () => {
        handleModeComment()
      },
      {
        enabled: canUseCommentMode,
      },
    ),
    ...bind(
      'workflow.organize',
      () => {
        void handleLayout()
      },
      { enabled: !nodesReadOnly },
    ),
    ...bind('workflow.zoom-to-fit', () => {
      handleViewportUserInteraction()
      fitView()
      void handleSyncWorkflowDraft()
    }),
    ...bind('workflow.zoom-to-100', () => {
      handleViewportUserInteraction()
      zoomTo(1)
      void handleSyncWorkflowDraft()
    }),
    ...bind('workflow.zoom-to-50', () => {
      handleViewportUserInteraction()
      zoomTo(0.5)
      void handleSyncWorkflowDraft()
    }),
    ...bind(
      'workflow.zoom-out',
      () => {
        constrainedZoomOut()
        void handleSyncWorkflowDraft()
      },
      { allowRepeat: true },
    ),
    ...bind(
      'workflow.zoom-in',
      () => {
        constrainedZoomIn()
        void handleSyncWorkflowDraft()
      },
      { allowRepeat: true },
    ),
    ...bind('workflow.download-import-log', () => {
      collaborationManager.downloadGraphImportLog()
    }),
  ]

  // Listen after React's delegated child handlers, then claim only events from this canvas.
  useHotkeys(hotkeys, workflowHotkeyOptions)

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
}
