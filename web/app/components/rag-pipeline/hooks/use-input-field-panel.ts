import type { InputFieldEditorProps } from '../components/panel/input-field/editor'
import { useStore, useWorkflowStore } from '@/app/components/workflow/store/workflow'

export const useInputFieldPanel = () => {
  const workflowStore = useWorkflowStore()
  const isPreviewing = useStore((state) => state.showInputFieldPreviewPanel)
  const isEditing = useStore((state) => !!state.inputFieldEditPanelProps)

  const closeAllInputFieldPanels = () => {
    const { setShowInputFieldPanel, setShowInputFieldPreviewPanel, setInputFieldEditPanelProps } =
      workflowStore.getState()

    setShowInputFieldPanel?.(false)
    setShowInputFieldPreviewPanel?.(false)
    setInputFieldEditPanelProps?.(null)
  }

  const toggleInputFieldPreviewPanel = () => {
    const { showInputFieldPreviewPanel, setShowInputFieldPreviewPanel } = workflowStore.getState()

    setShowInputFieldPreviewPanel?.(!showInputFieldPreviewPanel)
  }

  const toggleInputFieldEditPanel = (editContent: InputFieldEditorProps | null) => {
    const { setInputFieldEditPanelProps } = workflowStore.getState()

    setInputFieldEditPanelProps?.(editContent)
  }

  return {
    closeAllInputFieldPanels,
    toggleInputFieldPreviewPanel,
    toggleInputFieldEditPanel,
    isPreviewing,
    isEditing,
  }
}
