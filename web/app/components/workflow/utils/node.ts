import type { AgentLoopNodeType } from '../nodes/agent-loop/types'
import type { IterationNodeType } from '../nodes/iteration/types'
import type { LoopNodeType } from '../nodes/loop/types'
import type { CommonNodeType, Edge, Node } from '../types'
import { Position } from 'reactflow'
import { CUSTOM_SIMPLE_NODE } from '@/app/components/workflow/simple-node/constants'
import { isExternalAgentWorkflowPreviewData } from '@/features/agent-v2/external-agent/workflow-preview/types'
import { CUSTOM_NODE } from '../constants'
import { createDefaultAgentLoopScaffold } from '../nodes/agent-loop/scaffold'
import { isAgentV2NodeData } from '../nodes/agent-v2/types'
import { isHumanInputV2NodeData } from '../nodes/human-input-v2/types'
import { BlockEnum } from '../types'
import { getIterationStartNode, getLoopStartNode } from './node-start'

export function getNodeCatalogType(data: CommonNodeType): BlockEnum {
  if (isExternalAgentWorkflowPreviewData(data)) return BlockEnum.AgentV2
  if (isAgentV2NodeData(data)) return BlockEnum.AgentV2
  if (isHumanInputV2NodeData(data)) return BlockEnum.HumanInputV2
  return data.type
}

export function getNodePersistedType(catalogType: BlockEnum): BlockEnum {
  if (catalogType === BlockEnum.AgentV2) return BlockEnum.Agent
  if (catalogType === BlockEnum.HumanInputV2) return BlockEnum.HumanInput
  return catalogType
}

export function generateNewNode({
  data,
  position,
  id,
  zIndex,
  type,
  isChatflow,
  ...rest
}: Omit<Node, 'id'> & { id?: string; isChatflow?: boolean }): {
  newNode: Node
  newIterationStartNode?: Node
  newLoopStartNode?: Node
  newChildNodes?: Node[]
  newChildEdges?: Edge[]
} {
  const newNode = {
    id: id || `${Date.now()}`,
    type: type || CUSTOM_NODE,
    data,
    position,
    targetPosition: Position.Left,
    sourcePosition: Position.Right,
    zIndex:
      data.type === BlockEnum.Iteration ||
      data.type === BlockEnum.Loop ||
      data.type === BlockEnum.AgentLoop
        ? 0
        : zIndex,
    ...rest,
  } as Node

  if (data.type === BlockEnum.Iteration) {
    const newIterationStartNode = getIterationStartNode(newNode.id)
    ;(newNode.data as IterationNodeType).start_node_id = newIterationStartNode.id
    ;(newNode.data as IterationNodeType)._children = [
      { nodeId: newIterationStartNode.id, nodeType: BlockEnum.IterationStart },
    ]
    return {
      newNode,
      newIterationStartNode,
    }
  }

  if (data.type === BlockEnum.Loop) {
    const newLoopStartNode = getLoopStartNode(newNode.id)
    ;(newNode.data as LoopNodeType).start_node_id = newLoopStartNode.id
    ;(newNode.data as LoopNodeType)._children = [
      { nodeId: newLoopStartNode.id, nodeType: BlockEnum.LoopStart },
    ]
    return {
      newNode,
      newLoopStartNode,
    }
  }

  if (data.type === BlockEnum.AgentLoop) {
    const scaffold = createDefaultAgentLoopScaffold({
      agentLoopId: newNode.id,
      isChatflow,
    })
    const loopData = newNode.data as AgentLoopNodeType
    loopData.start_node_id = scaffold.startNodeId
    loopData._children = scaffold.childrenMeta
    if (isChatflow) {
      loopData.persist_in_conversation = true
    }
    loopData.sandbox = {
      enabled: loopData.sandbox?.enabled ?? true,
      mode: isChatflow ? 'persistent' : 'ephemeral',
      idle_hibernate_seconds: loopData.sandbox?.idle_hibernate_seconds ?? 300,
      command_timeout_seconds: loopData.sandbox?.command_timeout_seconds ?? 60,
      requires_approval: Boolean(loopData.sandbox?.requires_approval),
    }
    loopData.width = scaffold.width
    loopData.height = scaffold.height
    newNode.width = scaffold.width
    newNode.height = scaffold.height
    return {
      newNode,
      newChildNodes: scaffold.childNodes,
      newChildEdges: scaffold.childEdges,
    }
  }

  return {
    newNode,
  }
}

export const genNewNodeTitleFromOld = (oldTitle: string) => {
  const match = /\((\d+)\)\s*$/.exec(oldTitle)

  if (match && match.index > 0) {
    const rawTitle = oldTitle.slice(0, match.index)
    if (!/[\r\n\u2028\u2029]/.test(rawTitle)) {
      const title = rawTitle.trimEnd() || rawTitle.slice(0, 1)
      const num = Number.parseInt(match[1]!, 10)
      return `${title} (${num + 1})`
    }
  }
  return `${oldTitle} (1)`
}

export const getTopLeftNodePosition = (nodes: Node[]) => {
  let minX = Infinity
  let minY = Infinity

  nodes.forEach((node) => {
    if (node.position.x < minX) minX = node.position.x

    if (node.position.y < minY) minY = node.position.y
  })

  return {
    x: minX,
    y: minY,
  }
}

export const getNestedNodePosition = (node: Node, parentNode: Node) => {
  return {
    x: node.position.x - parentNode.position.x,
    y: node.position.y - parentNode.position.y,
  }
}

export const getNodesWithSameDefaultDataType = (
  nodes: Node[],
  nodeType: BlockEnum,
  defaultValue: Partial<Node['data']>,
) => {
  const dataType = defaultValue.type ?? nodeType
  const discriminatorEntries = (['agent_node_kind', 'version'] as const)
    .map((key) => [key, (defaultValue as Record<string, unknown>)[key]] as const)
    .filter(([, value]) => value !== undefined)

  if (dataType !== nodeType && discriminatorEntries.length > 0) {
    return nodes.filter(
      (node) =>
        node.data.type === dataType &&
        discriminatorEntries.every(
          ([key, value]) => (node.data as Record<string, unknown>)[key] === value,
        ),
    )
  }

  return nodes.filter((node) => node.data.type === dataType)
}

export const hasRetryNode = (nodeType?: BlockEnum) => {
  return (
    nodeType === BlockEnum.LLM ||
    nodeType === BlockEnum.Tool ||
    nodeType === BlockEnum.HttpRequest ||
    nodeType === BlockEnum.Code
  )
}

export const getNodeCustomTypeByNodeDataType = (nodeType: BlockEnum) => {
  if (nodeType === BlockEnum.LoopEnd || nodeType === BlockEnum.AgentLoopEnd)
    return CUSTOM_SIMPLE_NODE
}
