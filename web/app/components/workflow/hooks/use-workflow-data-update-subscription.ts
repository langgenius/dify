import type { Dispatch, SetStateAction } from 'react'
import type { Viewport } from 'reactflow'
import type { ConversationVariable, Edge, EnvironmentVariable, Node } from '../types'
import type { EventEmitterValue } from '@/context/event-emitter'
import { useReactFlow } from 'reactflow'
import { useEventEmitterSubscription } from '@/context/event-emitter'
import { WORKFLOW_DATA_UPDATE } from '../constants'
import { useWorkflowStore } from '../store/workflow'
import { useCollaborativeWorkflow } from './use-collaborative-workflow'
import { useTakeDraftReplacement } from './use-take-draft-replacement'

export type WorkflowDataUpdatePayload = {
  nodes: Node[]
  edges: Edge[]
  viewport?: Viewport
  hash?: string
  replacementId?: string | null
  features?: unknown
  conversation_variables?: ConversationVariable[]
  environment_variables?: EnvironmentVariable[]
}

type UseWorkflowDataUpdateSubscriptionParams = {
  setNodes: Dispatch<SetStateAction<Node[]>>
  setEdges: Dispatch<SetStateAction<Edge[]>>
  onWorkflowDataUpdate?: (v: WorkflowDataUpdatePayload) => void
}

export const useWorkflowDataUpdateSubscription = ({
  setNodes,
  setEdges,
  onWorkflowDataUpdate,
}: UseWorkflowDataUpdateSubscriptionParams) => {
  const workflowStore = useWorkflowStore()
  const reactflow = useReactFlow()
  const collaborativeWorkflow = useCollaborativeWorkflow()
  const takeDraftReplacement = useTakeDraftReplacement()

  useEventEmitterSubscription((v: EventEmitterValue) => {
    if (typeof v === 'object' && v.type === WORKFLOW_DATA_UPDATE) {
      const payload = v.payload as WorkflowDataUpdatePayload
      const { setControlPromptEditorRerenderKey, setSyncWorkflowDraftHash } =
        workflowStore.getState()
      setNodes(payload.nodes)
      collaborativeWorkflow.setNodes(payload.nodes, false)
      setEdges(payload.edges)
      collaborativeWorkflow.setEdges(payload.edges, false)
      workflowStore.setState({ contextMenuTarget: undefined })

      if (payload.viewport) reactflow.setViewport(payload.viewport)

      if (payload.hash) setSyncWorkflowDraftHash(payload.hash, payload)

      onWorkflowDataUpdate?.(payload)
      if (payload.replacementId !== undefined) takeDraftReplacement(payload.replacementId, payload)

      setTimeout(() => setControlPromptEditorRerenderKey(Date.now()))
    }
  })
}
