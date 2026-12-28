import type { WorkflowFeaturesConfigPayload } from '@dify/contracts/api/console/apps/types.gen'
import type { StartNodeType } from './nodes/start/types'
import type { CommonNodeType, InputVar, Node } from './types'
import type { PromptVariable } from '@/models/debug'
import { useAtomValue } from 'jotai'
import { useQueryState } from 'nuqs'
import { useNodes } from 'reactflow'
import { VoiceFeatureItems } from '@/app/components/app/voice-feature-items'
import { useFeaturesStore } from '@/app/components/base/features/hooks'
import NewFeaturePanel from '@/app/components/base/features/new-feature-panel'
import {
  pricingQueryParamName,
  pricingQueryParser,
} from '@/app/components/billing/pricing/query-params'
import { reportRequestError } from '@/app/query-error-toast'
import { updateFeatures } from '@/service/workflow'
import { webSocketClient } from './collaboration/core/websocket-manager'
import { editorAppIdAtom, isChatflowAtom } from './editor-resource/state'
import { useNodesReadOnly } from './hooks/use-workflow'
import useConfig from './nodes/start/use-config'
import { useStore } from './store/workflow'
import { InputVarType } from './types'

const Features = () => {
  const setShowFeaturesPanel = useStore((s) => s.setShowFeaturesPanel)
  const appId = useAtomValue(editorAppIdAtom)
  const isChatflow = useAtomValue(isChatflowAtom)
  const [pricing] = useQueryState(pricingQueryParamName, pricingQueryParser)
  const { nodesReadOnly } = useNodesReadOnly()
  const featuresStore = useFeaturesStore()
  const nodes = useNodes<CommonNodeType>()
  const startNode = nodes.find((node) => node.data.type === 'start')
  const { id, data } = startNode as Node<StartNodeType>
  const { handleAddVariable } = useConfig(id, data)

  const handleAddOpeningStatementVariable = (variables: PromptVariable[]) => {
    const newVariable = variables[0]
    const startNodeVariable: InputVar = {
      variable: newVariable!.key,
      label: newVariable!.name,
      type: InputVarType.textInput,
      max_length: newVariable!.max_length,
      required: newVariable!.required || false,
      options: [],
    }
    handleAddVariable(startNodeVariable)
  }

  const handleFeaturesChange = async () => {
    if (!appId || !featuresStore) return

    try {
      const currentFeatures = featuresStore.getState().features

      // Transform features to match the expected server format (same as doSyncWorkflowDraft)
      const transformedFeatures: WorkflowFeaturesConfigPayload = {
        opening_statement: currentFeatures.opening?.enabled
          ? currentFeatures.opening?.opening_statement || ''
          : '',
        suggested_questions: currentFeatures.opening?.enabled
          ? currentFeatures.opening?.suggested_questions || []
          : [],
        suggested_questions_after_answer: currentFeatures.suggested,
        text_to_speech: currentFeatures.text2speech,
        speech_to_text: currentFeatures.speech2text,
        retriever_resource: currentFeatures.citation,
        sensitive_word_avoidance: currentFeatures.moderation,
        file_upload: currentFeatures.file,
      }

      await updateFeatures({
        appId,
        features: transformedFeatures,
      })

      // Emit update event to other connected clients
      const socket = webSocketClient.getSocket(appId)
      if (socket) {
        socket.emit('collaboration_event', {
          type: 'vars_and_features_update',
        })
      }
    } catch (error) {
      console.error('Failed to update features:', error)
      reportRequestError(error)
    }

    setShowFeaturesPanel(true)
  }

  return (
    <NewFeaturePanel
      show={pricing !== 'open'}
      isChatMode={isChatflow}
      voiceFeatureItems={
        <VoiceFeatureItems
          isChatMode={isChatflow}
          inWorkflow
          disabled={nodesReadOnly}
          onChange={() => {
            void handleFeaturesChange()
          }}
        />
      }
      disabled={nodesReadOnly}
      onChange={() => {
        void handleFeaturesChange()
      }}
      onClose={() => setShowFeaturesPanel(false)}
      onAutoAddPromptVariable={handleAddOpeningStatementVariable}
      workflowVariables={data.variables}
    />
  )
}

export default Features
