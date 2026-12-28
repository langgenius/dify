import { useEffect, useLayoutEffect } from 'react'
import { useStorageValue } from '@/utils/storage'
import { useStore, useWorkflowStore } from '../store/workflow'
import {
  controlModeStorage,
  nodePanelWidthStorage,
  previewPanelWidthStorage,
  variableInspectPanelHeightStorage,
} from './local-storage-options'

export const WorkflowLocalStorageBridge = () => {
  const storedNodePanelWidth = useStorageValue(nodePanelWidthStorage)
  const storedPreviewPanelWidth = useStorageValue(previewPanelWidthStorage)
  const storedVariableInspectPanelHeight = useStorageValue(variableInspectPanelHeightStorage)
  const storedControlMode = useStorageValue(controlModeStorage)

  const workflowStore = useWorkflowStore()
  const setNodePanelWidth = useStore((state) => state.setNodePanelWidth)
  const setPanelWidth = useStore((state) => state.setPanelWidth)
  const setPreviewPanelWidth = useStore((state) => state.setPreviewPanelWidth)
  const setVariableInspectPanelHeight = useStore((state) => state.setVariableInspectPanelHeight)
  const setControlMode = useStore((state) => state.setControlMode)

  useLayoutEffect(() => {
    if (storedNodePanelWidth === null) return

    setNodePanelWidth(storedNodePanelWidth)
    setPanelWidth(storedNodePanelWidth)
  }, [setNodePanelWidth, setPanelWidth, storedNodePanelWidth])

  useLayoutEffect(() => {
    if (storedPreviewPanelWidth !== null) setPreviewPanelWidth(storedPreviewPanelWidth)
  }, [setPreviewPanelWidth, storedPreviewPanelWidth])

  useLayoutEffect(() => {
    if (storedVariableInspectPanelHeight !== null)
      setVariableInspectPanelHeight(storedVariableInspectPanelHeight)
  }, [setVariableInspectPanelHeight, storedVariableInspectPanelHeight])

  useLayoutEffect(() => {
    if (storedControlMode) setControlMode(storedControlMode)
  }, [setControlMode, storedControlMode])

  useEffect(() => {
    let previousControlMode = workflowStore.getState().controlMode

    return workflowStore.subscribe((state) => {
      if (state.controlMode !== previousControlMode) {
        previousControlMode = state.controlMode
        controlModeStorage.set(state.controlMode)
      }
    })
  }, [workflowStore])

  return null
}
