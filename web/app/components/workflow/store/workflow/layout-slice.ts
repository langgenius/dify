import type { StateCreator } from 'zustand'

export type LayoutSliceShape = {
  workflowCanvasWidth?: number
  workflowCanvasHeight?: number
  setWorkflowCanvasWidth: (width: number) => void
  setWorkflowCanvasHeight: (height: number) => void
  rightPanelWidth?: number
  setRightPanelWidth: (width: number) => void
  resizingNodePanelWidth?: number
  setResizingNodePanelWidth: (width: number | undefined) => void
  otherPanelWidth: number
  setOtherPanelWidth: (width: number) => void
}

export const createLayoutSlice: StateCreator<LayoutSliceShape> = (set) => ({
  workflowCanvasWidth: undefined,
  workflowCanvasHeight: undefined,
  setWorkflowCanvasWidth: (width) =>
    set((state) => (state.workflowCanvasWidth === width ? state : { workflowCanvasWidth: width })),
  setWorkflowCanvasHeight: (height) =>
    set((state) =>
      state.workflowCanvasHeight === height ? state : { workflowCanvasHeight: height },
    ),
  rightPanelWidth: undefined,
  setRightPanelWidth: (width) =>
    set((state) => (state.rightPanelWidth === width ? state : { rightPanelWidth: width })),
  // The node panel's width while its edge is dragged. Its stored preference changes on release.
  resizingNodePanelWidth: undefined,
  setResizingNodePanelWidth: (width) => set(() => ({ resizingNodePanelWidth: width })),
  otherPanelWidth: 0,
  setOtherPanelWidth: (width) =>
    set((state) => (state.otherPanelWidth === width ? state : { otherPanelWidth: width })),
})
