import type { useNodesSyncDraft } from './use-nodes-sync-draft'
import type { useWorkflowRun } from './use-workflow-run'
import { useAtomValue } from 'jotai'
import { useStoreApi } from 'reactflow'
import { useFeaturesStore } from '@/app/components/base/features/hooks'
import { isChatflowAtom } from '@/app/components/workflow/editor-resource/state'
import { TriggerType } from '@/app/components/workflow/header/test-run-menu.types'
import { useWorkflowInteractions } from '@/app/components/workflow/hooks/use-workflow-panel-interactions'
import { getTestCredentialNodes } from '@/app/components/workflow/nodes/tool/authorization'
import { useWorkflowStore } from '@/app/components/workflow/store/workflow'
import { BlockEnum, WorkflowRunningStatus } from '@/app/components/workflow/types'

type HandleRun = ReturnType<typeof useWorkflowRun>['handleRun']
type DoSyncWorkflowDraft = ReturnType<typeof useNodesSyncDraft>['doSyncWorkflowDraft']

export const useWorkflowStartRun = (
  handleRun: HandleRun,
  doSyncWorkflowDraft: DoSyncWorkflowDraft,
) => {
  const store = useStoreApi()
  const workflowStore = useWorkflowStore()
  const featuresStore = useFeaturesStore()
  const isChatflow = useAtomValue(isChatflowAtom)
  const { handleCancelDebugAndPreviewPanel } = useWorkflowInteractions()

  const openChecklistIfInvalid = () => {
    const { checklistItems, setChecklistOpen } = workflowStore.getState()
    if (checklistItems.length === 0) return false

    setChecklistOpen(true)
    return true
  }

  const handleWorkflowStartRunInWorkflow = async () => {
    const {
      debugPreviewController,
      workflowRunningData,
      showDebugAndPreviewPanel,
      setShowDebugAndPreviewPanel,
      setShowInputsPanel,
      setShowEnvPanel,
      setShowGlobalVariablePanel,
    } = workflowStore.getState()

    if (workflowRunningData?.result.status === WorkflowRunningStatus.Running) return

    if (!showDebugAndPreviewPanel && openChecklistIfInvalid()) return

    const { getNodes } = store.getState()
    const nodes = getNodes()
    const startNode = nodes.find((node) => node.data.type === BlockEnum.Start)
    if (!startNode) return

    const startVariables = startNode?.data.variables || []
    const fileSettings = featuresStore!.getState().features.file

    setShowEnvPanel(false)
    setShowGlobalVariablePanel(false)

    if (showDebugAndPreviewPanel) {
      handleCancelDebugAndPreviewPanel()
      return
    }

    if (
      !startVariables.length &&
      !fileSettings?.image?.enabled &&
      !getTestCredentialNodes(nodes).length
    ) {
      await doSyncWorkflowDraft()
      if (debugPreviewController.signal.aborted) return
      if (openChecklistIfInvalid()) return
      handleRun({ inputs: {}, files: [] })
      setShowDebugAndPreviewPanel(true)
      setShowInputsPanel(false)
    } else {
      setShowDebugAndPreviewPanel(true)
      setShowInputsPanel(true)
    }
  }

  const handleWorkflowTriggerScheduleRunInWorkflow = async (nodeId?: string) => {
    if (!nodeId) return

    const {
      debugPreviewController,
      workflowRunningData,
      showDebugAndPreviewPanel,
      setShowDebugAndPreviewPanel,
      setShowInputsPanel,
      setShowEnvPanel,
      setShowGlobalVariablePanel,
      setListeningTriggerType,
      setListeningTriggerNodeId,
      setListeningTriggerNodeIds,
      setListeningTriggerIsAll,
    } = workflowStore.getState()

    if (workflowRunningData?.result.status === WorkflowRunningStatus.Running) return

    if (!showDebugAndPreviewPanel && openChecklistIfInvalid()) return

    const { getNodes } = store.getState()
    const nodes = getNodes()
    const scheduleNode = nodes.find(
      (node) => node.id === nodeId && node.data.type === BlockEnum.TriggerSchedule,
    )

    if (!scheduleNode) {
      console.warn('handleWorkflowTriggerScheduleRunInWorkflow: schedule node not found', nodeId)
      return
    }

    setShowEnvPanel(false)
    setShowGlobalVariablePanel(false)

    if (showDebugAndPreviewPanel) {
      handleCancelDebugAndPreviewPanel()
      return
    }

    setListeningTriggerType(BlockEnum.TriggerSchedule)
    setListeningTriggerNodeId(nodeId)
    setListeningTriggerNodeIds([nodeId])
    setListeningTriggerIsAll(false)

    await doSyncWorkflowDraft()
    if (debugPreviewController.signal.aborted) return
    if (openChecklistIfInvalid()) {
      handleCancelDebugAndPreviewPanel()
      return
    }
    handleRun({}, undefined, {
      mode: TriggerType.Schedule,
      scheduleNodeId: nodeId,
    })
    setShowDebugAndPreviewPanel(true)
    setShowInputsPanel(false)
  }

  const handleWorkflowTriggerWebhookRunInWorkflow = async ({ nodeId }: { nodeId: string }) => {
    if (!nodeId) return

    const {
      debugPreviewController,
      workflowRunningData,
      showDebugAndPreviewPanel,
      setShowDebugAndPreviewPanel,
      setShowInputsPanel,
      setShowEnvPanel,
      setShowGlobalVariablePanel,
      setListeningTriggerType,
      setListeningTriggerNodeId,
      setListeningTriggerNodeIds,
      setListeningTriggerIsAll,
    } = workflowStore.getState()

    if (workflowRunningData?.result.status === WorkflowRunningStatus.Running) return

    if (openChecklistIfInvalid()) return

    const { getNodes } = store.getState()
    const nodes = getNodes()
    const webhookNode = nodes.find(
      (node) => node.id === nodeId && node.data.type === BlockEnum.TriggerWebhook,
    )

    if (!webhookNode) {
      console.warn('handleWorkflowTriggerWebhookRunInWorkflow: webhook node not found', nodeId)
      return
    }

    setShowEnvPanel(false)
    setShowGlobalVariablePanel(false)

    if (!showDebugAndPreviewPanel) setShowDebugAndPreviewPanel(true)

    setShowInputsPanel(false)
    setListeningTriggerType(BlockEnum.TriggerWebhook)
    setListeningTriggerNodeId(nodeId)
    setListeningTriggerNodeIds([nodeId])
    setListeningTriggerIsAll(false)

    await doSyncWorkflowDraft()
    if (debugPreviewController.signal.aborted) return
    if (openChecklistIfInvalid()) {
      handleCancelDebugAndPreviewPanel()
      return
    }
    handleRun({ node_id: nodeId }, undefined, {
      mode: TriggerType.Webhook,
      webhookNodeId: nodeId,
    })
  }

  const handleWorkflowTriggerPluginRunInWorkflow = async (nodeId?: string) => {
    if (!nodeId) return
    const {
      debugPreviewController,
      workflowRunningData,
      showDebugAndPreviewPanel,
      setShowDebugAndPreviewPanel,
      setShowInputsPanel,
      setShowEnvPanel,
      setShowGlobalVariablePanel,
      setListeningTriggerType,
      setListeningTriggerNodeId,
      setListeningTriggerNodeIds,
      setListeningTriggerIsAll,
    } = workflowStore.getState()

    if (workflowRunningData?.result.status === WorkflowRunningStatus.Running) return

    if (openChecklistIfInvalid()) return

    const { getNodes } = store.getState()
    const nodes = getNodes()
    const pluginNode = nodes.find(
      (node) => node.id === nodeId && node.data.type === BlockEnum.TriggerPlugin,
    )

    if (!pluginNode) {
      console.warn('handleWorkflowTriggerPluginRunInWorkflow: plugin node not found', nodeId)
      return
    }

    setShowEnvPanel(false)
    setShowGlobalVariablePanel(false)

    if (!showDebugAndPreviewPanel) setShowDebugAndPreviewPanel(true)

    setShowInputsPanel(false)
    setListeningTriggerType(BlockEnum.TriggerPlugin)
    setListeningTriggerNodeId(nodeId)
    setListeningTriggerNodeIds([nodeId])
    setListeningTriggerIsAll(false)

    await doSyncWorkflowDraft()
    if (debugPreviewController.signal.aborted) return
    if (openChecklistIfInvalid()) {
      handleCancelDebugAndPreviewPanel()
      return
    }
    handleRun({ node_id: nodeId }, undefined, {
      mode: TriggerType.Plugin,
      pluginNodeId: nodeId,
    })
  }

  const handleWorkflowRunAllTriggersInWorkflow = async (nodeIds: string[]) => {
    if (!nodeIds.length) return
    const {
      debugPreviewController,
      workflowRunningData,
      showDebugAndPreviewPanel,
      setShowDebugAndPreviewPanel,
      setShowInputsPanel,
      setShowEnvPanel,
      setShowGlobalVariablePanel,
      setListeningTriggerIsAll,
      setListeningTriggerNodeIds,
      setListeningTriggerNodeId,
    } = workflowStore.getState()

    if (workflowRunningData?.result.status === WorkflowRunningStatus.Running) return

    if (openChecklistIfInvalid()) return

    setShowEnvPanel(false)
    setShowGlobalVariablePanel(false)
    setShowInputsPanel(false)
    setListeningTriggerIsAll(true)
    setListeningTriggerNodeIds(nodeIds)
    setListeningTriggerNodeId(null)

    if (!showDebugAndPreviewPanel) setShowDebugAndPreviewPanel(true)

    await doSyncWorkflowDraft()
    if (debugPreviewController.signal.aborted) return
    if (openChecklistIfInvalid()) {
      handleCancelDebugAndPreviewPanel()
      return
    }
    handleRun({ node_ids: nodeIds }, undefined, {
      mode: TriggerType.All,
      allNodeIds: nodeIds,
    })
  }

  const handleWorkflowStartRunInChatflow = async () => {
    const {
      showDebugAndPreviewPanel,
      setShowDebugAndPreviewPanel,
      setHistoryWorkflowData,
      setShowEnvPanel,
      setShowChatVariablePanel,
      setShowGlobalVariablePanel,
    } = workflowStore.getState()

    if (!showDebugAndPreviewPanel && openChecklistIfInvalid()) return

    setShowEnvPanel(false)
    setShowChatVariablePanel(false)
    setShowGlobalVariablePanel(false)

    if (showDebugAndPreviewPanel) handleCancelDebugAndPreviewPanel()
    else setShowDebugAndPreviewPanel(true)

    setHistoryWorkflowData(undefined)
  }

  const handleStartWorkflowRun = () => {
    if (!isChatflow) handleWorkflowStartRunInWorkflow()
    else handleWorkflowStartRunInChatflow()
  }

  return {
    handleStartWorkflowRun,
    handleWorkflowStartRunInWorkflow,
    handleWorkflowStartRunInChatflow,
    handleWorkflowTriggerScheduleRunInWorkflow,
    handleWorkflowTriggerWebhookRunInWorkflow,
    handleWorkflowTriggerPluginRunInWorkflow,
    handleWorkflowRunAllTriggersInWorkflow,
  }
}
