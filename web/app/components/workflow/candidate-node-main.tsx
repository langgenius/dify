import type { ComponentProps } from 'react'
import type { Node } from './types'
import { produce } from 'immer'
import { useEffect, useEffectEvent } from 'react'
import { useReactFlow, useViewport } from 'reactflow'
import { isExternalAgentWorkflowPreviewData } from '@/features/agent-v2/external-agent/workflow-preview/types'
import { CUSTOM_NODE } from './constants'
import { useAutoGenerateWebhookUrl } from './hooks/use-auto-generate-webhook-url'
import { useCollaborativeWorkflow } from './hooks/use-collaborative-workflow'
import { useNodesInteractions } from './hooks/use-nodes-interactions'
import { useNodesSyncDraft } from './hooks/use-nodes-sync-draft'
import { useWorkflowHistory, WorkflowHistoryEvent } from './hooks/use-workflow-history'
import CustomNode from './nodes'
import { createDefaultAgentLoopScaffold } from './nodes/agent-loop/scaffold'
import { useCreateInlineAgentBinding } from './nodes/agent-v2/hooks'
import { isAgentV2NodeData, needsInlineAgentBindingCreation } from './nodes/agent-v2/types'
import CustomNoteNode from './note-node'
import { useAtomValue } from 'jotai'
import { isChatflowAtom } from './editor-resource/state'
import { CUSTOM_NOTE_NODE } from './note-node/constants'
import { useStore, useWorkflowStore } from './store/workflow'
import { BlockEnum } from './types'
import { getIterationStartNode, getLoopStartNode } from './utils/node-start'

type Props = {
  candidateNode: Node
}
const CandidateNodeMain = ({ candidateNode }: Props) => {
  const reactflow = useReactFlow()
  const workflowStore = useWorkflowStore()
  const isChatflow = useAtomValue(isChatflowAtom)
  const mousePosition = useStore((s) => s.mousePosition)
  const { zoom } = useViewport()
  const { handleNodeSelect } = useNodesInteractions()
  const { saveStateToHistory } = useWorkflowHistory()
  const { handleSyncWorkflowDraft } = useNodesSyncDraft()
  const autoGenerateWebhookUrl = useAutoGenerateWebhookUrl()
  const collaborativeWorkflow = useCollaborativeWorkflow()
  const { createInlineAgentBinding } = useCreateInlineAgentBinding()

  const handleClick = useEffectEvent((e: MouseEvent) => {
    e.preventDefault()
    const { screenToFlowPosition } = reactflow
    const { nodes, setNodes } = collaborativeWorkflow.getState()
    const { x, y } = screenToFlowPosition({ x: mousePosition.pageX, y: mousePosition.pageY })
    const shouldCreateInlineAgentBinding =
      isAgentV2NodeData(candidateNode.data) && needsInlineAgentBindingCreation(candidateNode.data)
    const newNodes = produce(nodes, (draft) => {
      if (shouldCreateInlineAgentBinding) {
        draft.forEach((node) => {
          node.data.selected = false
        })
      }
      draft.push({
        ...candidateNode,
        data: {
          ...candidateNode.data,
          _isCandidate: false,
          _isTempNode: shouldCreateInlineAgentBinding ? true : candidateNode.data._isTempNode,
          selected: shouldCreateInlineAgentBinding ? true : candidateNode.data.selected,
        },
        position: {
          x,
          y,
        },
      })
      if (candidateNode.data.type === BlockEnum.Iteration)
        draft.push(getIterationStartNode(candidateNode.id))

      if (candidateNode.data.type === BlockEnum.Loop) draft.push(getLoopStartNode(candidateNode.id))
    })
    if (candidateNode.data.type === BlockEnum.AgentLoop) {
      const isChatflowCanvas = isChatflow || nodes.some((n) => n.data.type === BlockEnum.Answer)
      const scaffold = createDefaultAgentLoopScaffold({
        agentLoopId: candidateNode.id,
        isChatflow: isChatflowCanvas,
      })
      const placedNodes = produce(newNodes, (draft) => {
        const container = draft.find((n) => n.id === candidateNode.id)
        if (container) {
          container.width = scaffold.width
          container.height = scaffold.height
          container.data = {
            ...container.data,
            width: scaffold.width,
            height: scaffold.height,
            start_node_id: scaffold.startNodeId,
            _children: scaffold.childrenMeta,
            ...(isChatflowCanvas
              ? {
                  persist_in_conversation: true,
                }
              : {}),
          }
        }
        draft.push(...scaffold.childNodes)
      })
      const { edges, setEdges } = collaborativeWorkflow.getState()
      setNodes(placedNodes)
      setEdges([...edges, ...scaffold.childEdges])
    } else {
      setNodes(newNodes)
    }
    if (candidateNode.type === CUSTOM_NOTE_NODE)
      saveStateToHistory(WorkflowHistoryEvent.NoteAdd, { nodeId: candidateNode.id })
    else saveStateToHistory(WorkflowHistoryEvent.NodeAdd, { nodeId: candidateNode.id })

    workflowStore.setState({ candidateNode: undefined })

    if (candidateNode.type === CUSTOM_NOTE_NODE) handleNodeSelect(candidateNode.id)

    if (candidateNode.data.type === BlockEnum.TriggerWebhook) {
      handleSyncWorkflowDraft(true, true, {
        onSuccess: () => autoGenerateWebhookUrl(candidateNode.id),
      })
    }

    if (shouldCreateInlineAgentBinding) {
      workflowStore.getState().setOpenInlineAgentPanelNodeId(candidateNode.id)
      handleSyncWorkflowDraft(true, true)
      createInlineAgentBinding(candidateNode.id, {
        onError: () => {
          const { nodes, setNodes } = collaborativeWorkflow.getState()
          setNodes(nodes.filter((node) => node.id !== candidateNode.id))
        },
        onSuccess: (binding) => {
          const { nodes, setNodes } = collaborativeWorkflow.getState()
          setNodes(
            produce(nodes, (draft) => {
              const node = draft.find((node) => node.id === candidateNode.id)
              if (node) {
                if (isAgentV2NodeData(node.data) && needsInlineAgentBindingCreation(node.data))
                  node.data.agent_binding = binding
                node.data._openInlineAgentPanel = true
                delete node.data._isTempNode
              }
            }),
          )
          handleSyncWorkflowDraft(true, true)
        },
      })
      return
    }

    if (
      isAgentV2NodeData(candidateNode.data) ||
      isExternalAgentWorkflowPreviewData(candidateNode.data)
    )
      handleSyncWorkflowDraft(true, true)
  })

  const handleContextMenu = useEffectEvent((e: MouseEvent) => {
    e.preventDefault()
    workflowStore.setState({ candidateNode: undefined })
  })

  useEffect(() => {
    const onClick = (e: MouseEvent) => handleClick(e)
    const onContextMenu = (e: MouseEvent) => handleContextMenu(e)
    window.addEventListener('click', onClick)
    window.addEventListener('contextmenu', onContextMenu)
    return () => {
      window.removeEventListener('click', onClick)
      window.removeEventListener('contextmenu', onContextMenu)
    }
  }, [])

  return (
    <div
      className="absolute"
      style={{
        left: mousePosition.elementX,
        top: mousePosition.elementY,
        transform: `scale(${zoom})`,
        transformOrigin: '0 0',
      }}
    >
      {candidateNode.type === CUSTOM_NODE && (
        <CustomNode {...(candidateNode as unknown as ComponentProps<typeof CustomNode>)} />
      )}
      {candidateNode.type === CUSTOM_NOTE_NODE && (
        <CustomNoteNode {...(candidateNode as unknown as ComponentProps<typeof CustomNoteNode>)} />
      )}
    </div>
  )
}

export default CandidateNodeMain
