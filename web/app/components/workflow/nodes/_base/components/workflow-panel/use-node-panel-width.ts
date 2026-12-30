import { nodePanelWidthStorage } from '@/app/components/workflow/persistence/local-storage-options'
import { usePreferredSize } from '@/app/components/workflow/persistence/use-preferred-size'
import { useStore } from '@/app/components/workflow/store/workflow'

const MIN_NODE_PANEL_WIDTH = 400
// Space the canvas keeps beside the open panels.
const RESERVED_CANVAS_WIDTH = 400

export const useNodePanelWidth = () => {
  const workflowCanvasWidth = useStore((s) => s.workflowCanvasWidth)
  const otherPanelWidth = useStore((s) => s.otherPanelWidth)

  return usePreferredSize(nodePanelWidthStorage, {
    min: MIN_NODE_PANEL_WIDTH,
    max: workflowCanvasWidth
      ? Math.max(
          MIN_NODE_PANEL_WIDTH,
          workflowCanvasWidth - otherPanelWidth - RESERVED_CANVAS_WIDTH,
        )
      : 720,
  })
}
