import type { EditorResource } from '../../editor-resource/resource'
import type { AssignerNodeType } from '../../nodes/assigner/types'
import type { IterationNodeType } from '../../nodes/iteration/types'
import type { LoopNodeType } from '../../nodes/loop/types'
import type { Edge, Node, OnNodeAdd, ValueSelector } from '../../types'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'
import { CUSTOM_EDGE, NESTED_ELEMENT_Z_INDEX, NODE_WIDTH_X_OFFSET, X_OFFSET } from '../../constants'
import { editorResourceKindAtom } from '../../editor-resource/state'
import { useCollaborativeWorkflow } from '../../hooks/use-collaborative-workflow'
import { useNodesSyncDraft } from '../../hooks/use-nodes-sync-draft'
import { useWorkflowHistory, WorkflowHistoryEvent } from '../../hooks/use-workflow-history'
import {
  getNodeUsedVars,
  updateNodeVars,
} from '../../nodes/_base/components/variable/node-used-vars'
import { hasAgentV2OutputRoutes } from '../../nodes/agent-v2/types'
import { AssignerNodeInputType } from '../../nodes/assigner/types'
import { notifyHumanInputInsertionBlocked } from '../../nodes/human-input-v2/migration/insertion-feedback'
import { getHumanInputNodesInsertionBlocker } from '../../nodes/human-input-v2/migration/policy'
import { getTransferredToolData } from '../../nodes/tool/authorization-config'
import { BlockEnum } from '../../types'
import { getNodesConnectedSourceOrTargetHandleIdsMap } from '../../utils/workflow'

type SnippetInsertPayload = Parameters<OnNodeAdd>[1]

type LegacyAssignerNodeType = Node['data'] & {
  assigned_variable_selector?: ValueSelector
  input_variable_selector?: ValueSelector
}

const getSnippetGraph = (graph: Record<string, unknown> | undefined) => {
  if (!graph) return { nodes: [] as Node[], edges: [] as Edge[] }

  return {
    nodes: Array.isArray(graph.nodes) ? (graph.nodes as Node[]) : [],
    edges: Array.isArray(graph.edges) ? (graph.edges as Edge[]) : [],
  }
}

const getRootNodes = (nodes: Node[]) => {
  const rootNodes = nodes.filter((node) => !node.parentId)
  return rootNodes.length ? rootNodes : nodes
}

const getSnippetBoundaryNodes = (nodes: Node[], edges: Edge[]) => {
  const rootNodes = getRootNodes(nodes)
  const rootNodeIds = new Set(rootNodes.map((node) => node.id))
  const incomingNodeIds = new Set<string>()
  const outgoingNodeIds = new Set<string>()

  edges.forEach((edge) => {
    if (!rootNodeIds.has(edge.source) || !rootNodeIds.has(edge.target)) return

    outgoingNodeIds.add(edge.source)
    incomingNodeIds.add(edge.target)
  })

  return {
    entryNodes: rootNodes.filter((node) => !incomingNodeIds.has(node.id)),
    exitNodes: rootNodes.filter((node) => !outgoingNodeIds.has(node.id)),
  }
}

const canConnectToTarget = (node: Node) => {
  return node.data.type !== BlockEnum.DataSource
}

const canConnectFromSource = (node: Node) => {
  return (
    node.data.type !== BlockEnum.IfElse &&
    node.data.type !== BlockEnum.QuestionClassifier &&
    !hasAgentV2OutputRoutes(node.data) &&
    node.data.type !== BlockEnum.HumanInput &&
    node.data.type !== BlockEnum.LoopEnd
  )
}

const getInsertAnchor = (currentNodes: Node[], insertPayload?: SnippetInsertPayload) => {
  const prevNode = insertPayload?.prevNodeId
    ? currentNodes.find((node) => node.id === insertPayload.prevNodeId)
    : undefined
  const nextNode = insertPayload?.nextNodeId
    ? currentNodes.find((node) => node.id === insertPayload.nextNodeId)
    : undefined

  if (nextNode) {
    return {
      x: nextNode.position.x,
      y: nextNode.position.y,
    }
  }

  if (prevNode) {
    return {
      x: prevNode.position.x + (prevNode.width ?? 0) + X_OFFSET,
      y: prevNode.position.y,
    }
  }
}

const remapSnippetNodeVariableReferences = (node: Node, idMapping: Map<string, string>) => {
  return getNodeUsedVars(node).reduce((currentNode, selector) => {
    if (!Array.isArray(selector) || !selector.length) return currentNode

    const mappedNodeId = idMapping.get(selector[0]!)
    if (!mappedNodeId) return currentNode

    return updateNodeVars(currentNode, selector, [mappedNodeId, ...selector.slice(1)])
  }, node)
}

const remapSnippetNodeId = (nodeId: string | undefined, idMapping: Map<string, string>) => {
  if (!nodeId) return nodeId

  return idMapping.get(nodeId) ?? nodeId
}

const remapSnippetValueSelector = (
  selector: ValueSelector | undefined,
  idMapping: Map<string, string>,
) => {
  if (!Array.isArray(selector) || !selector.length) return selector

  const mappedNodeId = idMapping.get(selector[0]!)
  if (!mappedNodeId) return selector

  return [mappedNodeId, ...selector.slice(1)]
}

const remapSnippetAssignerReferences = (node: Node, idMapping: Map<string, string>): Node => {
  if (node.data.type !== BlockEnum.Assigner) return node

  const assignerData = node.data as AssignerNodeType
  if (assignerData.version === '2') {
    const data: AssignerNodeType = {
      ...assignerData,
      items: (assignerData.items ?? []).map((item) => ({
        ...item,
        variable_selector: remapSnippetValueSelector(item.variable_selector, idMapping)!,
        value:
          item.input_type === AssignerNodeInputType.variable
            ? remapSnippetValueSelector(item.value, idMapping)
            : item.value,
      })),
    }

    return {
      ...node,
      data,
    }
  }

  const legacyAssignerData = node.data as LegacyAssignerNodeType
  const data: LegacyAssignerNodeType = {
    ...legacyAssignerData,
    assigned_variable_selector: remapSnippetValueSelector(
      legacyAssignerData.assigned_variable_selector,
      idMapping,
    ),
    input_variable_selector: remapSnippetValueSelector(
      legacyAssignerData.input_variable_selector,
      idMapping,
    ),
  }

  return {
    ...node,
    data,
  }
}

const remapSnippetNodeStructuralReferences = (node: Node, idMapping: Map<string, string>): Node => {
  const data = {
    ...node.data,
    iteration_id: remapSnippetNodeId(node.data.iteration_id, idMapping),
    loop_id: remapSnippetNodeId(node.data.loop_id, idMapping),
  }

  if (data.type === BlockEnum.Iteration) {
    const iterationData = data as IterationNodeType
    const remappedIterationData: IterationNodeType = {
      ...iterationData,
      start_node_id: remapSnippetNodeId(iterationData.start_node_id, idMapping)!,
      output_selector: remapSnippetValueSelector(iterationData.output_selector, idMapping)!,
    }

    return {
      ...node,
      data: remappedIterationData,
    }
  }

  if (data.type === BlockEnum.Loop) {
    const loopData = data as LoopNodeType
    const remappedLoopData: LoopNodeType = {
      ...loopData,
      start_node_id: remapSnippetNodeId(loopData.start_node_id, idMapping)!,
    }

    return {
      ...node,
      data: remappedLoopData,
    }
  }

  return { ...node, data }
}

const remapSnippetGraph = (
  currentNodes: Node[],
  snippetNodes: Node[],
  snippetEdges: Edge[],
  resourceKind: EditorResource['kind'],
  insertPayload?: SnippetInsertPayload,
) => {
  const existingIds = new Set(currentNodes.map((node) => node.id))
  const idMapping = new Map<string, string>()
  const rootNodes = snippetNodes.filter((node) => !node.parentId)
  const minRootX = rootNodes.length ? Math.min(...rootNodes.map((node) => node.position.x)) : 0
  const minRootY = rootNodes.length ? Math.min(...rootNodes.map((node) => node.position.y)) : 0
  const currentMaxX = currentNodes.length
    ? Math.max(
        ...currentNodes.map((node) => {
          const nodeX = node.positionAbsolute?.x ?? node.position.x
          return nodeX + (node.width ?? 0)
        }),
      )
    : 0
  const currentMinY = currentNodes.length
    ? Math.min(...currentNodes.map((node) => node.positionAbsolute?.y ?? node.position.y))
    : 0
  const insertAnchor = getInsertAnchor(currentNodes, insertPayload)
  const offsetX = (insertAnchor?.x ?? (currentNodes.length ? currentMaxX + 80 : 80)) - minRootX
  const offsetY = (insertAnchor?.y ?? (currentNodes.length ? currentMinY : 80)) - minRootY

  snippetNodes.forEach((node, index) => {
    // Keep IDs compatible with runtime variable templates, including on collisions.
    let nextId = `${Date.now() + index}`
    while (existingIds.has(nextId)) nextId = `${Number(nextId) + 1}`
    existingIds.add(nextId)
    idMapping.set(node.id, nextId)
  })

  const nodes = snippetNodes.map((node) => {
    const nextParentId = node.parentId ? idMapping.get(node.parentId) : undefined
    const isRootNode = !node.parentId

    const remappedNode = {
      ...node,
      id: idMapping.get(node.id)!,
      parentId: nextParentId,
      position: isRootNode
        ? {
            x: node.position.x + offsetX,
            y: node.position.y + offsetY,
          }
        : node.position,
      positionAbsolute: node.positionAbsolute
        ? isRootNode
          ? {
              x: node.positionAbsolute.x + offsetX,
              y: node.positionAbsolute.y + offsetY,
            }
          : node.positionAbsolute
        : undefined,
      selected: true,
      data: {
        ...getTransferredToolData(node.data, resourceKind, (id) => idMapping.get(id)),
        selected: true,
        _children: node.data._children?.map((child) => ({
          ...child,
          nodeId: idMapping.get(child.nodeId) ?? child.nodeId,
        })),
      },
    }

    const structurallyRemappedNode = remapSnippetNodeStructuralReferences(remappedNode, idMapping)

    const variableRemappedNode = remapSnippetNodeVariableReferences(
      structurallyRemappedNode,
      idMapping,
    )
    return remapSnippetAssignerReferences(variableRemappedNode, idMapping)
  })

  const edges = snippetEdges.map((edge) => ({
    ...edge,
    id: `${idMapping.get(edge.source)}-${edge.sourceHandle}-${idMapping.get(edge.target)}-${edge.targetHandle}`,
    source: idMapping.get(edge.source)!,
    target: idMapping.get(edge.target)!,
    selected: false,
    data: edge.data
      ? {
          ...edge.data,
          _connectedNodeIsSelected: true,
        }
      : edge.data,
  }))

  return { nodes, edges }
}

const getCurrentEdge = (edges: Edge[], insertPayload?: SnippetInsertPayload) => {
  if (!insertPayload?.prevNodeId || !insertPayload.nextNodeId) return undefined

  return edges.find(
    (edge) =>
      edge.source === insertPayload.prevNodeId &&
      edge.target === insertPayload.nextNodeId &&
      (edge.sourceHandle || 'source') === (insertPayload.prevNodeSourceHandle || 'source') &&
      (edge.targetHandle || 'target') === (insertPayload.nextNodeTargetHandle || 'target'),
  )
}

const getParentNode = (nodes: Node[], insertPayload?: SnippetInsertPayload) => {
  const prevNode = insertPayload?.prevNodeId
    ? nodes.find((node) => node.id === insertPayload.prevNodeId)
    : undefined
  const nextNode = insertPayload?.nextNodeId
    ? nodes.find((node) => node.id === insertPayload.nextNodeId)
    : undefined
  const parentId = prevNode?.parentId ?? nextNode?.parentId

  return parentId ? nodes.find((node) => node.id === parentId) : undefined
}

const createBoundaryEdges = ({
  currentNodes,
  insertPayload,
  entryNodes,
  exitNodes,
}: {
  currentNodes: Node[]
  insertPayload?: SnippetInsertPayload
  entryNodes: Node[]
  exitNodes: Node[]
}) => {
  const prevNode = insertPayload?.prevNodeId
    ? currentNodes.find((node) => node.id === insertPayload.prevNodeId)
    : undefined
  const nextNode = insertPayload?.nextNodeId
    ? currentNodes.find((node) => node.id === insertPayload.nextNodeId)
    : undefined
  const parentNode = getParentNode(currentNodes, insertPayload)
  const isInIteration = parentNode?.data.type === BlockEnum.Iteration
  const isInLoop = parentNode?.data.type === BlockEnum.Loop
  const zIndex = parentNode ? NESTED_ELEMENT_Z_INDEX : 0
  const incomingEdges: Edge[] = []
  const outgoingEdges: Edge[] = []

  if (prevNode) {
    incomingEdges.push(
      ...entryNodes.filter(canConnectToTarget).map((entryNode) => {
        const sourceHandle = insertPayload?.prevNodeSourceHandle || 'source'
        const targetHandle = 'target'

        return {
          id: `${prevNode.id}-${sourceHandle}-${entryNode.id}-${targetHandle}`,
          type: CUSTOM_EDGE,
          source: prevNode.id,
          sourceHandle,
          target: entryNode.id,
          targetHandle,
          data: {
            sourceType: prevNode.data.type,
            targetType: entryNode.data.type,
            isInIteration,
            isInLoop,
            iteration_id: isInIteration ? parentNode?.id : undefined,
            loop_id: isInLoop ? parentNode?.id : undefined,
            _connectedNodeIsSelected: true,
          },
          zIndex,
        }
      }),
    )
  }

  if (nextNode) {
    outgoingEdges.push(
      ...exitNodes.filter(canConnectFromSource).map((exitNode) => {
        const sourceHandle = 'source'
        const targetHandle = insertPayload?.nextNodeTargetHandle || 'target'

        return {
          id: `${exitNode.id}-${sourceHandle}-${nextNode.id}-${targetHandle}`,
          type: CUSTOM_EDGE,
          source: exitNode.id,
          sourceHandle,
          target: nextNode.id,
          targetHandle,
          data: {
            sourceType: exitNode.data.type,
            targetType: nextNode.data.type,
            isInIteration,
            isInLoop,
            iteration_id: isInIteration ? parentNode?.id : undefined,
            loop_id: isInLoop ? parentNode?.id : undefined,
            _connectedNodeIsSelected: true,
          },
          zIndex,
        }
      }),
    )
  }

  return [...incomingEdges, ...outgoingEdges]
}

export const useInsertSnippet = () => {
  const resourceKind = useAtomValue(editorResourceKindAtom)
  const { t } = useTranslation(['snippet', 'workflow'])
  const { t: workflowT } = useTranslation(['workflow'])
  const queryClient = useQueryClient()
  const collaborativeWorkflow = useCollaborativeWorkflow()
  const { handleSyncWorkflowDraft } = useNodesSyncDraft()
  const { saveStateToHistory } = useWorkflowHistory()
  const { mutate: incrementSnippetUseCount } = useMutation(
    consoleQuery.workspaces.current.customizedSnippets.bySnippetId.useCount.increment.post.mutationOptions(
      {
        // The snippet is already inserted; a use that was not counted is not the user's concern.
        meta: { errorToast: false },
      },
    ),
  )

  const handleInsertSnippet = useCallback(
    async (snippetId: string, insertPayload?: SnippetInsertPayload) => {
      try {
        const workflow = await queryClient.query(
          consoleQuery.snippets.bySnippetId.workflows.publish.get.queryOptions({
            meta: { errorToast: false },
            input: {
              params: { snippet_id: snippetId },
            },
          }),
        )
        const { nodes: snippetNodes, edges: snippetEdges } = getSnippetGraph(workflow.graph)

        if (!snippetNodes.length) return

        const { nodes: currentNodes, setNodes, edges, setEdges } = collaborativeWorkflow.getState()
        const insertionBlocker = getHumanInputNodesInsertionBlocker(currentNodes, snippetNodes)
        if (insertionBlocker) {
          notifyHumanInputInsertionBlocked(insertionBlocker, workflowT)
          return false
        }
        const remappedGraph = remapSnippetGraph(
          currentNodes,
          snippetNodes,
          snippetEdges,
          resourceKind,
          insertPayload,
        )
        const parentNode = getParentNode(currentNodes, insertPayload)
        const rootNodeIds = new Set(getRootNodes(remappedGraph.nodes).map((node) => node.id))
        const rootSnippetNodes = remappedGraph.nodes.filter((node) => rootNodeIds.has(node.id))
        const currentEdge = getCurrentEdge(edges, insertPayload)
        const { entryNodes, exitNodes } = getSnippetBoundaryNodes(
          remappedGraph.nodes,
          remappedGraph.edges,
        )
        const boundaryEdges = createBoundaryEdges({
          currentNodes,
          insertPayload,
          entryNodes,
          exitNodes,
        })
        const changes = [
          ...(currentEdge ? [{ type: 'remove', edge: currentEdge }] : []),
          ...boundaryEdges.map((edge) => ({ type: 'add', edge })),
        ]
        const nodesConnectedSourceOrTargetHandleIdsMap =
          getNodesConnectedSourceOrTargetHandleIdsMap(changes, [
            ...currentNodes,
            ...remappedGraph.nodes,
          ])
        const remappedNodesById = new Map(remappedGraph.nodes.map((node) => [node.id, node]))
        const firstEntryNode = entryNodes.find(canConnectToTarget) ?? entryNodes[0]
        const clearedNodes = currentNodes.map((node) => ({
          ...node,
          selected: false,
          position:
            insertPayload?.nextNodeId && node.id === insertPayload.nextNodeId
              ? {
                  ...node.position,
                  x: node.position.x + NODE_WIDTH_X_OFFSET,
                }
              : node.position,
          data: {
            ...node.data,
            selected: false,
            ...nodesConnectedSourceOrTargetHandleIdsMap[node.id],
            _children:
              parentNode?.id === node.id
                ? [
                    ...(node.data._children ?? []),
                    ...rootSnippetNodes.map((rootNode) => ({
                      nodeId: rootNode.id,
                      nodeType: rootNode.data.type,
                    })),
                  ]
                : node.data._children,
            start_node_id:
              node.id === parentNode?.id &&
              node.data.start_node_id === insertPayload?.nextNodeId &&
              firstEntryNode
                ? firstEntryNode.id
                : node.data.start_node_id,
            startNodeType:
              node.id === parentNode?.id &&
              node.data.start_node_id === insertPayload?.nextNodeId &&
              firstEntryNode
                ? firstEntryNode.data.type
                : node.data.startNodeType,
          },
        }))
        const insertedNodes = remappedGraph.nodes.map((node) => {
          const shouldMoveIntoParent = !!parentNode && rootNodeIds.has(node.id)
          const isInIteration = parentNode?.data.type === BlockEnum.Iteration
          const isInLoop = parentNode?.data.type === BlockEnum.Loop
          const snippetParentNode = node.parentId ? remappedNodesById.get(node.parentId) : undefined
          const isNestedInSnippet =
            snippetParentNode?.data.type === BlockEnum.Iteration ||
            snippetParentNode?.data.type === BlockEnum.Loop

          return {
            ...node,
            parentId: shouldMoveIntoParent ? parentNode.id : node.parentId,
            extent: shouldMoveIntoParent ? parentNode.extent : node.extent,
            zIndex: shouldMoveIntoParent || isNestedInSnippet ? NESTED_ELEMENT_Z_INDEX : 0,
            data: {
              ...node.data,
              ...nodesConnectedSourceOrTargetHandleIdsMap[node.id],
              isInIteration: shouldMoveIntoParent ? isInIteration : node.data.isInIteration,
              isInLoop: shouldMoveIntoParent ? isInLoop : node.data.isInLoop,
              iteration_id:
                shouldMoveIntoParent && isInIteration ? parentNode.id : node.data.iteration_id,
              loop_id: shouldMoveIntoParent && isInLoop ? parentNode.id : node.data.loop_id,
            },
          }
        })
        const nextNodes = [...clearedNodes, ...insertedNodes]
        const finalNodesById = new Map(nextNodes.map((node) => [node.id, node]))
        const insertedEdges = remappedGraph.edges.map((edge) => {
          const sourceNode = finalNodesById.get(edge.source)
          const targetNode = finalNodesById.get(edge.target)
          const sourceParentNode = sourceNode?.parentId
            ? finalNodesById.get(sourceNode.parentId)
            : undefined
          const targetParentNode = targetNode?.parentId
            ? finalNodesById.get(targetNode.parentId)
            : undefined
          const nestedParentNode = [sourceParentNode, targetParentNode].find(
            (node) => node?.data.type === BlockEnum.Iteration || node?.data.type === BlockEnum.Loop,
          )
          const isInIteration = nestedParentNode?.data.type === BlockEnum.Iteration
          const isInLoop = nestedParentNode?.data.type === BlockEnum.Loop

          return {
            ...edge,
            data: {
              ...edge.data,
              isInIteration,
              iteration_id: isInIteration ? nestedParentNode.id : undefined,
              isInLoop,
              loop_id: isInLoop ? nestedParentNode.id : undefined,
            },
            zIndex: nestedParentNode ? NESTED_ELEMENT_Z_INDEX : 0,
          }
        })

        if (!setNodes(nextNodes)) return false
        setEdges([
          ...edges
            .filter((edge) => edge.id !== currentEdge?.id)
            .map((edge) => ({
              ...edge,
              data: {
                ...edge.data,
                _connectedNodeIsSelected: false,
              },
            })),
          ...insertedEdges,
          ...boundaryEdges,
        ])
        saveStateToHistory(WorkflowHistoryEvent.NodePaste, {
          nodeId: remappedGraph.nodes[0]?.id,
        })
        handleSyncWorkflowDraft()
        incrementSnippetUseCount({
          params: { snippet_id: snippetId },
        })
        return true
      } catch (error) {
        toast.error(getErrorMessage(error) ?? t(($) => $.createFailed, { ns: 'snippet' }))
        return false
      }
    },
    [
      collaborativeWorkflow,
      handleSyncWorkflowDraft,
      incrementSnippetUseCount,
      queryClient,
      resourceKind,
      saveStateToHistory,
      t,
      workflowT,
    ],
  )

  return {
    handleInsertSnippet,
  }
}
