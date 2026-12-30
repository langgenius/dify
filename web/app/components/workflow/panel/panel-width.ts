import { useState } from 'react'
import { useStore as useReactFlowStore } from 'reactflow'
import { useStorageValue } from '@/utils/storage'
import { previewPanelWidthStorage } from '../persistence/local-storage-options'
import { useStore } from '../store/workflow'

const MIN_PREVIEW_PANEL_WIDTH = 400

export const getPreviewPanelMaxWidth = (
  workflowCanvasWidth: number | undefined,
  hasSelectedNode: boolean,
) => {
  if (!workflowCanvasWidth) return 1024

  // Keep the canvas visible and allow an open node panel to shrink to its minimum.
  const reservedWidth = 400 + (hasSelectedNode ? 400 : 0)
  return Math.max(MIN_PREVIEW_PANEL_WIDTH, workflowCanvasWidth - reservedWidth)
}

/** The width being dragged, or else the preferred one, held to what the canvas can spare now. */
export const usePreviewPanelWidth = () => {
  const preferredWidth = useStorageValue(previewPanelWidthStorage)
  const [draftWidth, setDraftWidth] = useState<number>()
  const workflowCanvasWidth = useStore((s) => s.workflowCanvasWidth)
  const hasSelectedNode = useReactFlowStore((s) => s.getNodes().some((node) => node.data.selected))
  const maxWidth = getPreviewPanelMaxWidth(workflowCanvasWidth, hasSelectedNode)

  return {
    width: Math.max(MIN_PREVIEW_PANEL_WIDTH, Math.min(draftWidth ?? preferredWidth, maxWidth)),
    minWidth: MIN_PREVIEW_PANEL_WIDTH,
    maxWidth,
    setDraftWidth,
    commitWidth: (width: number) => {
      previewPanelWidthStorage.set(width)
      setDraftWidth(undefined)
    },
  }
}
