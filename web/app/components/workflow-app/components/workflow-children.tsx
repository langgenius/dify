import type {
  BlockDefaultValue,
  TriggerDefaultValue,
} from '@/app/components/workflow/block-selector/types'
import { lazy, memo, Suspense, useCallback } from 'react'
import { START_INITIAL_POSITION } from '@/app/components/workflow/constants'
import { useHooksStore } from '@/app/components/workflow/hooks-store/store'
import { useAutoGenerateWebhookUrl } from '@/app/components/workflow/hooks/use-auto-generate-webhook-url'
import { useCollaborativeWorkflow } from '@/app/components/workflow/hooks/use-collaborative-workflow'
import { useNodesSyncDraft } from '@/app/components/workflow/hooks/use-nodes-sync-draft'
import { useWorkflowNodeCatalog } from '@/app/components/workflow/node-catalog'
import PluginDependency from '@/app/components/workflow/plugin-dependency'
import { useStore } from '@/app/components/workflow/store/workflow'
import { BlockEnum } from '@/app/components/workflow/types'
import { generateNewNode } from '@/app/components/workflow/utils/node'
import { useAutoOnboarding } from '../hooks/use-auto-onboarding'
import WorkflowHeader from './workflow-header'

const Features = lazy(() => import('@/app/components/workflow/features'))
const WorkflowOnboardingModal = lazy(() => import('./workflow-onboarding-modal'))

const getTriggerPluginNodeData = (
  triggerConfig: TriggerDefaultValue,
  fallbackTitle?: string,
  fallbackDesc?: string,
) => {
  return {
    plugin_id: triggerConfig.plugin_id,
    provider_id: triggerConfig.provider_name,
    provider_type: triggerConfig.provider_type,
    provider_name: triggerConfig.provider_name,
    event_name: triggerConfig.event_name,
    event_label: triggerConfig.event_label,
    event_description: triggerConfig.event_description,
    title: triggerConfig.event_label || triggerConfig.title || fallbackTitle,
    desc: triggerConfig.event_description || fallbackDesc,
    output_schema: { ...triggerConfig.output_schema },
    parameters_schema: triggerConfig.paramSchemas ? [...triggerConfig.paramSchemas] : [],
    config: { ...triggerConfig.params },
    subscription_id: triggerConfig.subscription_id,
    plugin_unique_identifier: triggerConfig.plugin_unique_identifier,
    is_team_authorization: triggerConfig.is_team_authorization,
    meta: triggerConfig.meta ? { ...triggerConfig.meta } : undefined,
  }
}

const WorkflowChildren = () => {
  const showFeaturesPanel = useStore((s) => s.showFeaturesPanel)
  const showOnboarding = useStore((s) => s.showOnboarding)
  const canEdit = useHooksStore((s) => s.accessControl.canEdit)
  const setShowOnboarding = useStore((s) => s.setShowOnboarding)
  const setHasSelectedStartNode = useStore((s) => s.setHasSelectedStartNode)
  const setShouldAutoOpenStartNodeSelector = useStore((s) => s.setShouldAutoOpenStartNodeSelector)
  const collaborativeWorkflow = useCollaborativeWorkflow()
  const availableNodesMetaData = useWorkflowNodeCatalog()
  const { handleSyncWorkflowDraft } = useNodesSyncDraft()
  const { handleOnboardingClose } = useAutoOnboarding()

  const autoGenerateWebhookUrl = useAutoGenerateWebhookUrl()

  const handleCloseOnboarding = useCallback(() => {
    handleOnboardingClose()
  }, [handleOnboardingClose])

  const handleSelectStartNode = useCallback(
    (nodeType: BlockEnum, toolConfig?: BlockDefaultValue) => {
      if (!canEdit) return

      const { nodes, setNodes, setEdges } = collaborativeWorkflow.getState()
      if (nodes.some((node) => node.data.type !== BlockEnum.StartPlaceholder)) {
        handleOnboardingClose()
        return
      }

      const nodeDefault = availableNodesMetaData.nodesMap?.[nodeType]
      if (!nodeDefault?.defaultValue) return

      const baseNodeData = { ...nodeDefault.defaultValue }

      const mergedNodeData = (() => {
        if (nodeType !== BlockEnum.TriggerPlugin || !toolConfig) {
          return {
            ...baseNodeData,
            ...toolConfig,
          }
        }

        const triggerNodeData = getTriggerPluginNodeData(
          toolConfig as TriggerDefaultValue,
          baseNodeData.title,
          baseNodeData.desc,
        )

        return {
          ...baseNodeData,
          ...triggerNodeData,
          config: {
            ...(baseNodeData as { config?: Record<string, any> }).config,
            ...triggerNodeData.config,
          },
        }
      })()

      const { newNode } = generateNewNode({
        data: {
          ...mergedNodeData,
        } as any,
        position: START_INITIAL_POSITION,
      })

      if (!setNodes([newNode])) return
      setEdges([])

      setShowOnboarding?.(false)
      setHasSelectedStartNode?.(true)
      setShouldAutoOpenStartNodeSelector?.(true)

      handleSyncWorkflowDraft(true, false, {
        onSuccess: () => {
          autoGenerateWebhookUrl(newNode.id)
        },
        onError: () => {
          console.error('Failed to save node to draft')
        },
      })
    },
    [
      availableNodesMetaData,
      autoGenerateWebhookUrl,
      canEdit,
      collaborativeWorkflow,
      handleOnboardingClose,
      handleSyncWorkflowDraft,
      setHasSelectedStartNode,
      setShouldAutoOpenStartNodeSelector,
      setShowOnboarding,
    ],
  )

  return (
    <>
      <PluginDependency />
      {showFeaturesPanel && (
        <Suspense fallback={null}>
          <Features />
        </Suspense>
      )}
      {canEdit && showOnboarding && (
        <Suspense fallback={null}>
          <WorkflowOnboardingModal
            isShow={showOnboarding}
            onClose={handleCloseOnboarding}
            onSelectStartNode={handleSelectStartNode}
          />
        </Suspense>
      )}
      <WorkflowHeader />
    </>
  )
}

export default memo(WorkflowChildren)
