import type { Node } from '../types'
import type { RunAndHistoryProps } from './run-and-history'
import { Separator } from '@langgenius/dify-ui/separator'
import { useAtomValue } from 'jotai'
import { useCallback } from 'react'
import { useStoreApi } from 'reactflow'
import { useInputFieldPanel } from '@/app/components/rag-pipeline/hooks/use-input-field-panel'
import { editorResourceKindAtom } from '../editor-resource/state'
import { useHooksStore } from '../hooks-store/store'
import { useNodesInteractions } from '../hooks/use-nodes-interactions'
import { useNodesReadOnly } from '../hooks/use-workflow'
import { useWorkflowInteractions } from '../hooks/use-workflow-panel-interactions'
import { useWorkflowRun } from '../hooks/use-workflow-run'
import { useStore, useWorkflowStore } from '../store/workflow'
import EditingTitle from './editing-title'
import EnvButton from './env-button'
import GlobalVariableButton from './global-variable-button'
import OnlineUsers from './online-users'
import RunAndHistory from './run-and-history'
import ScrollToSelectedNodeButton from './scroll-to-selected-node-button'
import { VersionHistoryButton } from './version-history-button'

export type HeaderInNormalProps = {
  components?: {
    title?: React.ReactNode
    left?: React.ReactNode
    middle?: React.ReactNode
    chatVariableTrigger?: React.ReactNode
    actions?: React.ReactNode
  }
  controls?: {
    showEnvButton?: boolean
    showGlobalVariableButton?: boolean
  }
  runAndHistoryProps?: RunAndHistoryProps
}
const HeaderInNormal = ({ components, controls, runAndHistoryProps }: HeaderInNormalProps) => {
  const workflowStore = useWorkflowStore()
  const canvasStore = useStoreApi()
  const { nodesReadOnly } = useNodesReadOnly()
  const canReleaseAndVersion = useHooksStore((s) => s.accessControl.canReleaseAndVersion)
  const { handleNodeSelect } = useNodesInteractions()
  const isApp = useAtomValue(editorResourceKindAtom) === 'app'
  const { handleCancelDebugAndPreviewPanel } = useWorkflowInteractions()
  const setShowWorkflowVersionHistoryPanel = useStore((s) => s.setShowWorkflowVersionHistoryPanel)
  const setShowEnvPanel = useStore((s) => s.setShowEnvPanel)
  const setShowDebugAndPreviewPanel = useStore((s) => s.setShowDebugAndPreviewPanel)
  const setShowVariableInspectPanel = useStore((s) => s.setShowVariableInspectPanel)
  const setShowChatVariablePanel = useStore((s) => s.setShowChatVariablePanel)
  const setShowGlobalVariablePanel = useStore((s) => s.setShowGlobalVariablePanel)
  const onWorkflowHistoryOpen = useHooksStore((s) => s.onWorkflowHistoryOpen)
  const { handleBackupDraft } = useWorkflowRun()
  const { closeAllInputFieldPanels } = useInputFieldPanel()
  const showEnvButton = controls?.showEnvButton !== false
  const showGlobalVariableButton = controls?.showGlobalVariableButton !== false
  const showContextButtons =
    !!components?.chatVariableTrigger || showEnvButton || showGlobalVariableButton

  const onStartRestoring = useCallback(() => {
    const selectedNode = (canvasStore.getState().getNodes() as Node[]).find(
      (node) => node.data.selected,
    )
    workflowStore.setState({ isRestoring: true })
    if (isApp) handleCancelDebugAndPreviewPanel()
    handleBackupDraft()
    // clear right panel
    if (selectedNode) handleNodeSelect(selectedNode.id, true)
    setShowWorkflowVersionHistoryPanel(true)
    setShowEnvPanel(false)
    if (!isApp) setShowDebugAndPreviewPanel(false)
    setShowVariableInspectPanel(false)
    setShowChatVariablePanel(false)
    setShowGlobalVariablePanel(false)
    onWorkflowHistoryOpen()
    closeAllInputFieldPanels()
  }, [
    workflowStore,
    canvasStore,
    isApp,
    handleCancelDebugAndPreviewPanel,
    handleBackupDraft,
    handleNodeSelect,
    setShowWorkflowVersionHistoryPanel,
    setShowEnvPanel,
    setShowDebugAndPreviewPanel,
    setShowVariableInspectPanel,
    setShowChatVariablePanel,
    setShowGlobalVariablePanel,
    onWorkflowHistoryOpen,
    closeAllInputFieldPanels,
  ])

  // Keep navigation independent of status text while reserving space for the actions.
  return (
    <div className="grid w-full grid-cols-[minmax(0,1fr)_auto_minmax(max-content,1fr)] items-center gap-2">
      <div className="min-w-0">{components?.title ?? <EditingTitle />}</div>
      <div>
        <ScrollToSelectedNodeButton />
      </div>
      <div className="flex items-center gap-2 justify-self-end">
        <OnlineUsers />
        {components?.left}
        <Separator decorative orientation="vertical" className="mx-auto h-3.5" />
        <RunAndHistory {...runAndHistoryProps} />
        {showContextButtons && (
          <div className="shrink-0 cursor-pointer rounded-lg border-[0.5px] border-components-button-secondary-border bg-components-button-secondary-bg shadow-xs backdrop-blur-[10px]">
            {components?.chatVariableTrigger}
            {showEnvButton && <EnvButton disabled={nodesReadOnly} />}
            {showGlobalVariableButton && <GlobalVariableButton disabled={nodesReadOnly} />}
          </div>
        )}
        {components?.middle}
        {canReleaseAndVersion && <VersionHistoryButton onClick={onStartRestoring} />}
        {components?.actions}
      </div>
    </div>
  )
}

export default HeaderInNormal
