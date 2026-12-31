import type { Edge, Node } from '../types'
import { BlockEnum, isTriggerNode } from '../types'

export const canRunBySingle = (nodeType: BlockEnum, isChildNode: boolean) => {
  // child node means in iteration or loop. Set value to iteration(or loop) may cause variable not exit problem in backend.
  if (isChildNode && nodeType === BlockEnum.Assigner) return false
  return (
    nodeType === BlockEnum.LLM ||
    nodeType === BlockEnum.KnowledgeRetrieval ||
    nodeType === BlockEnum.KnowledgeRetrievalV2 ||
    nodeType === BlockEnum.Code ||
    nodeType === BlockEnum.TemplateTransform ||
    nodeType === BlockEnum.QuestionClassifier ||
    nodeType === BlockEnum.HttpRequest ||
    nodeType === BlockEnum.Tool ||
    nodeType === BlockEnum.ParameterExtractor ||
    nodeType === BlockEnum.Iteration ||
    nodeType === BlockEnum.Agent ||
    nodeType === BlockEnum.AgentV2 ||
    nodeType === BlockEnum.DocExtractor ||
    nodeType === BlockEnum.Loop ||
    nodeType === BlockEnum.AgentLoop ||
    nodeType === BlockEnum.Start ||
    nodeType === BlockEnum.IfElse ||
    nodeType === BlockEnum.VariableAggregator ||
    nodeType === BlockEnum.Assigner ||
    nodeType === BlockEnum.HumanInput ||
    nodeType === BlockEnum.DataSource ||
    nodeType === BlockEnum.TriggerSchedule ||
    nodeType === BlockEnum.TriggerWebhook ||
    nodeType === BlockEnum.TriggerPlugin
  )
}

export const isSupportCustomRunForm = (nodeType: BlockEnum) => {
  return nodeType === BlockEnum.DataSource
}

type ConnectedSourceOrTargetNodesChange = {
  type: string
  edge: Edge
}[]
export const getNodesConnectedSourceOrTargetHandleIdsMap = (
  changes: ConnectedSourceOrTargetNodesChange,
  nodes: Node[],
) => {
  const nodesConnectedSourceOrTargetHandleIdsMap = {} as Record<string, any>

  changes.forEach((change) => {
    const { edge, type } = change
    const sourceNode = nodes.find((node) => node.id === edge.source)!
    if (sourceNode) {
      nodesConnectedSourceOrTargetHandleIdsMap[sourceNode.id] =
        nodesConnectedSourceOrTargetHandleIdsMap[sourceNode.id] || {
          _connectedSourceHandleIds: [...(sourceNode?.data._connectedSourceHandleIds || [])],
          _connectedTargetHandleIds: [...(sourceNode?.data._connectedTargetHandleIds || [])],
        }
    }

    const targetNode = nodes.find((node) => node.id === edge.target)!
    if (targetNode) {
      nodesConnectedSourceOrTargetHandleIdsMap[targetNode.id] =
        nodesConnectedSourceOrTargetHandleIdsMap[targetNode.id] || {
          _connectedSourceHandleIds: [...(targetNode?.data._connectedSourceHandleIds || [])],
          _connectedTargetHandleIds: [...(targetNode?.data._connectedTargetHandleIds || [])],
        }
    }

    if (sourceNode) {
      if (type === 'remove') {
        const index = nodesConnectedSourceOrTargetHandleIdsMap[
          sourceNode.id
        ]._connectedSourceHandleIds.findIndex(
          (handleId: string) => handleId === (edge.sourceHandle || 'source'),
        )
        if (index >= 0)
          nodesConnectedSourceOrTargetHandleIdsMap[sourceNode.id]._connectedSourceHandleIds.splice(
            index,
            1,
          )
      }

      if (type === 'add')
        nodesConnectedSourceOrTargetHandleIdsMap[sourceNode.id]._connectedSourceHandleIds.push(
          edge.sourceHandle || 'source',
        )
    }

    if (targetNode) {
      if (type === 'remove') {
        const index = nodesConnectedSourceOrTargetHandleIdsMap[
          targetNode.id
        ]._connectedTargetHandleIds.findIndex(
          (handleId: string) => handleId === (edge.targetHandle || 'target'),
        )
        if (index >= 0)
          nodesConnectedSourceOrTargetHandleIdsMap[targetNode.id]._connectedTargetHandleIds.splice(
            index,
            1,
          )
      }

      if (type === 'add')
        nodesConnectedSourceOrTargetHandleIdsMap[targetNode.id]._connectedTargetHandleIds.push(
          edge.targetHandle || 'target',
        )
    }
  })

  return nodesConnectedSourceOrTargetHandleIdsMap
}

export const getValidTreeNodes = (
  nodes: Node[],
  edges: readonly Pick<Edge, 'source' | 'target'>[],
) => {
  const targets = new Map(nodes.map(({ id }) => [id, [] as string[]]))
  for (const { source, target } of edges) {
    if (targets.has(target)) targets.get(source)?.push(target)
  }

  const reachable = new Set(
    nodes
      .filter(({ data }) => data.type === BlockEnum.Start || isTriggerNode(data.type))
      .map(({ id }) => id),
  )
  const incoming = new Map<string, number>()
  // A Set iterator also visits targets added during the walk. Unreachable parents don't affect depth.
  for (const source of reachable) {
    for (const target of targets.get(source) ?? []) {
      reachable.add(target)
      incoming.set(target, (incoming.get(target) ?? 0) + 1)
    }
  }

  // Process a join only after its longest incoming branch, regardless of edge order.
  let layer = [...reachable].filter((id) => !incoming.has(id))
  let processed = 0
  let maxDepth = 0
  while (layer.length) {
    const next: string[] = []
    for (const source of layer) {
      for (const target of targets.get(source) ?? []) {
        const remaining = incoming.get(target)! - 1
        incoming.set(target, remaining)
        if (!remaining) next.push(target)
      }
    }
    processed += layer.length
    maxDepth++
    layer = next
  }

  const containers = new Set(
    nodes
      .filter(
        ({ id, data }) =>
          reachable.has(id) &&
          (data.type === BlockEnum.Iteration ||
            data.type === BlockEnum.Loop ||
            data.type === BlockEnum.AgentLoop),
      )
      .map(({ id }) => id),
  )
  return {
    validNodes: nodes.filter(
      ({ id, parentId }) => reachable.has(id) || (parentId && containers.has(parentId)),
    ),
    maxDepth: processed === reachable.size ? maxDepth : Number.POSITIVE_INFINITY,
  }
}

export const getWorkflowPathDepthIssue = (depth: number, limit: number | null | undefined) =>
  limit != null && depth > limit ? { depth, limit } : undefined

export const hasErrorHandleNode = (nodeType?: BlockEnum) => {
  return (
    nodeType === BlockEnum.LLM ||
    nodeType === BlockEnum.Tool ||
    nodeType === BlockEnum.HttpRequest ||
    nodeType === BlockEnum.Code ||
    nodeType === BlockEnum.Agent ||
    nodeType === BlockEnum.AgentV2
  )
}
