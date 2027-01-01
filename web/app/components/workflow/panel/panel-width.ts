import { useStore as useReactFlowStore } from 'reactflow'
import { previewPanelWidthStorage } from '../persistence/local-storage-options'
import { usePreferredSize } from '../persistence/use-preferred-size'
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

export const usePreviewPanelWidth = () => {
  const workflowCanvasWidth = useStore((s) => s.workflowCanvasWidth)
  const hasSelectedNode = useReactFlowStore((s) => s.getNodes().some((node) => node.data.selected))

  return usePreferredSize(previewPanelWidthStorage, {
    min: MIN_PREVIEW_PANEL_WIDTH,
    max: getPreviewPanelMaxWidth(workflowCanvasWidth, hasSelectedNode),
  })
}
