import { nodePanelWidthStorage } from '@/app/components/workflow/persistence/local-storage-options'
import { useStore } from '@/app/components/workflow/store/workflow'
import { useStorageValue } from '@/utils/storage'

const MIN_NODE_PANEL_WIDTH = 400
// Space the canvas keeps beside the open panels.
const RESERVED_CANVAS_WIDTH = 400

/** The width being dragged, or else the preferred one, held to what the canvas and the panel beside it can spare now. */
export const useNodePanelWidth = () => {
  const preferredWidth = useStorageValue(nodePanelWidthStorage)
  const draftWidth = useStore((s) => s.draftNodePanelWidth)
  const setDraftWidth = useStore((s) => s.setDraftNodePanelWidth)
  const workflowCanvasWidth = useStore((s) => s.workflowCanvasWidth)
  const otherPanelWidth = useStore((s) => s.otherPanelWidth)
  const maxWidth = workflowCanvasWidth
    ? Math.max(MIN_NODE_PANEL_WIDTH, workflowCanvasWidth - otherPanelWidth - RESERVED_CANVAS_WIDTH)
    : 720

  return {
    width: Math.max(MIN_NODE_PANEL_WIDTH, Math.min(draftWidth ?? preferredWidth, maxWidth)),
    minWidth: MIN_NODE_PANEL_WIDTH,
    maxWidth,
    setDraftWidth,
    commitWidth: (width: number) => {
      nodePanelWidthStorage.set(width)
      setDraftWidth(undefined)
    },
  }
}
