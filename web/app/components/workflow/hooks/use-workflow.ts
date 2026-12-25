import type { Connection, ReactFlowState } from 'reactflow'
import type { Shape as WorkflowState } from '../store/workflow'
import type { Edge, Node, ValueSelector } from '../types'
import { useCallback, useMemo } from 'react'
import { useStore as useReactFlowStore } from 'reactflow'
import { CUSTOM_ITERATION_START_NODE } from '@/app/components/workflow/nodes/iteration-start/constants'
import { CUSTOM_LOOP_START_NODE } from '@/app/components/workflow/nodes/loop-start/constants'
import { SUPPORT_OUTPUT_VARS_NODE } from '../constants'
import { useHooksStore } from '../hooks-store/store'
import { findUsedVarNodes, updateNodeVars } from '../nodes/_base/components/variable/utils'
import { CUSTOM_NOTE_NODE } from '../note-node/constants'
import { useStore, useWorkflowStore } from '../store/workflow'
import { BlockEnum, WorkflowRunningStatus } from '../types'
import { getNodeCatalogType } from '../utils/node'
import { getWorkflowEntryNode } from '../utils/workflow-entry'
import { useAvailableBlocks } from './use-available-blocks'
import { useCollaborativeWorkflow } from './use-collaborative-workflow'
import { useNodesMetaData } from './use-nodes-meta-data'

const SUPPORT_OUTPUT_VARS_SET = new Set<string>(SUPPORT_OUTPUT_VARS_NODE)

type WorkflowConnections = readonly Pick<Edge, 'source' | 'target'>[]

type WorkflowGraphIndex = {
  nodeMap: Map<string, Node>
  incomersMap: Map<string, Node[]>
  outgoersMap: Map<string, Node[]>
}

const getOrCreate = <K, V>(map: Map<K, V>, key: K, create: () => V): V => {
  let value = map.get(key)
  if (!value) {
    value = create()
    map.set(key, value)
  }
  return value
}

const buildWorkflowGraphIndex = (nodes: Node[], edges: WorkflowConnections): WorkflowGraphIndex => {
  const nodeMap = new Map<string, Node>()
  for (const node of nodes) nodeMap.set(node.id, node)

  const targetIdsBySource = new Map<string, Set<string>>()
  const sourceIdsByTarget = new Map<string, Set<string>>()

  for (const edge of edges) {
    getOrCreate(targetIdsBySource, edge.source, () => new Set()).add(edge.target)
    getOrCreate(sourceIdsByTarget, edge.target, () => new Set()).add(edge.source)
  }

  const incomersMap = new Map<string, Node[]>()
  const outgoersMap = new Map<string, Node[]>()

  // Walk `nodes` in array order so neighbor lists match ReactFlow's getIncomers/getOutgoers order.
  for (const node of nodes) {
    const targets = targetIdsBySource.get(node.id)
    if (targets) {
      for (const targetId of targets) {
        getOrCreate(incomersMap, targetId, () => []).push(node)
      }
    }

    const sources = sourceIdsByTarget.get(node.id)
    if (sources) {
      for (const sourceId of sources) {
        getOrCreate(outgoersMap, sourceId, () => []).push(node)
      }
    }
  }

  return { nodeMap, incomersMap, outgoersMap }
}

const getBeforeNodesInSameBranchFromIndex = (nodeId: string, index: WorkflowGraphIndex): Node[] => {
  const { nodeMap, incomersMap } = index
  const currentNode = nodeMap.get(nodeId)
  if (!currentNode) return []

  const list: Node[] = []
  const seen = new Set<string>()

  if (currentNode.parentId) {
    const parentNode = nodeMap.get(currentNode.parentId)
    if (parentNode) {
      for (const item of getBeforeNodesInSameBranchFromIndex(parentNode.id, index)) {
        if (!seen.has(item.id)) {
          seen.add(item.id)
          list.push(item)
        }
      }
    }
  }

  const traverse = (root: Node) => {
    const incomers = incomersMap.get(root.id)
    if (!incomers?.length) return
    for (const node of incomers) {
      if (!seen.has(node.id)) {
        seen.add(node.id)
        list.push(node)
        traverse(node)
      }
    }
  }
  traverse(currentNode)

  return list.reverse().filter((item) => SUPPORT_OUTPUT_VARS_SET.has(item.data.type))
}

const includesConnectionBlock = (blocks: readonly BlockEnum[], type: BlockEnum) =>
  blocks.includes(type) ||
  // The add-node catalog hides legacy Human Input when V2 is enabled.
  // Existing legacy nodes still use the same connection rules as V2.
  (type === BlockEnum.HumanInput && blocks.includes(BlockEnum.HumanInputV2))

type WorkflowGraph = { nodes: Node[]; edges: Edge[] }

const createWorkflowGraphQueries = (
  readGraph: () => { nodes: Node[]; edges: WorkflowConnections },
  nodesMap: ReturnType<typeof useNodesMetaData>['nodesMap'],
) => {
  // Callers query every node of one graph in a row, so keep the index of the last graph.
  let indexed: { nodes: Node[]; edges: WorkflowConnections; index: WorkflowGraphIndex } | undefined
  const getIndex = (nodes: Node[], edges: WorkflowConnections) => {
    if (indexed?.nodes !== nodes || indexed.edges !== edges)
      indexed = { nodes, edges, index: buildWorkflowGraphIndex(nodes, edges) }
    return indexed.index
  }

  const getNodeById = (nodeId: string) => readGraph().nodes.find((node) => node.id === nodeId)

  const getTreeLeafNodes = (nodeId: string) => {
    const { nodes, edges } = readGraph()
    const { nodeMap, incomersMap, outgoersMap } = getIndex(nodes, edges)
    const currentNode = nodeMap.get(nodeId)

    let startNodes =
      nodes.filter((node) => nodesMap?.[node.data.type as BlockEnum]?.metaData.isStart) || []

    if (currentNode?.parentId) {
      const startNode = nodes.find(
        (node) =>
          node.parentId === currentNode.parentId &&
          (node.type === CUSTOM_ITERATION_START_NODE || node.type === CUSTOM_LOOP_START_NODE),
      )
      if (startNode) startNodes = [startNode]
    }

    if (!startNodes.length) return []

    const list: Node[] = []
    const visited = new Set<string>()
    const added = new Set<string>()

    const preOrder = (root: Node) => {
      if (root.id === nodeId || visited.has(root.id)) return
      visited.add(root.id)
      const outgoers = outgoersMap.get(root.id)

      if (outgoers?.length) {
        for (const outgoer of outgoers) preOrder(outgoer)
      } else if (!added.has(root.id)) {
        added.add(root.id)
        list.push(root)
      }
    }

    for (const startNode of startNodes) preOrder(startNode)

    for (const incomer of incomersMap.get(nodeId) ?? []) {
      if (!added.has(incomer.id)) {
        added.add(incomer.id)
        list.push(incomer)
      }
    }

    return list.filter((item) => SUPPORT_OUTPUT_VARS_SET.has(item.data.type))
  }

  const resolveBeforeNodes = (nodeId: string, newNodes?: Node[], newEdges?: Edge[]) => {
    const { nodes, edges } = readGraph()
    const index = getIndex(newNodes || nodes, newEdges || edges)
    return { beforeNodes: getBeforeNodesInSameBranchFromIndex(nodeId, index), index }
  }

  const getBeforeNodesInSameBranch = (nodeId: string, newNodes?: Node[], newEdges?: Edge[]) =>
    resolveBeforeNodes(nodeId, newNodes, newEdges).beforeNodes

  const getBeforeNodesInSameBranchIncludeParent = (
    nodeId: string,
    newNodes?: Node[],
    newEdges?: Edge[],
  ) => {
    const { beforeNodes, index } = resolveBeforeNodes(nodeId, newNodes, newEdges)
    const node = index.nodeMap.get(nodeId)
    const parentNode = node?.parentId ? index.nodeMap.get(node.parentId) : undefined
    if (parentNode) beforeNodes.push(parentNode)

    return beforeNodes
  }

  const getAfterNodesInSameBranch = (nodeId: string) => {
    const { nodes, edges } = readGraph()
    const { nodeMap, outgoersMap } = getIndex(nodes, edges)
    const currentNode = nodeMap.get(nodeId)

    if (!currentNode) return []
    const list: Node[] = [currentNode]
    const visited = new Set<string>([currentNode.id])

    const traverse = (root: Node) => {
      const outgoers = outgoersMap.get(root.id)
      if (!outgoers?.length) return
      for (const node of outgoers) {
        if (!visited.has(node.id)) {
          visited.add(node.id)
          list.push(node)
          traverse(node)
        }
      }
    }
    traverse(currentNode)

    return list
  }

  const getChildNodes = (nodeId: string) =>
    readGraph().nodes.filter((node) => node.parentId === nodeId)

  return {
    getNodeById,
    getTreeLeafNodes,
    getBeforeNodesInSameBranch,
    getBeforeNodesInSameBranchIncludeParent,
    getAfterNodesInSameBranch,
    getIterationNodeChildren: getChildNodes,
    getLoopNodeChildren: getChildNodes,
  }
}

// Pointer interactions write these fields to node data. No graph query depends on them.
const INTERACTION_DATA_KEYS = new Set(['selected', '_isEntering', '_isBundled', '_dimmed'])

const isSameNodeData = (a: Node['data'], b: Node['data']) => {
  if (a === b) return true

  const left = a as Record<string, unknown>
  const right = b as Record<string, unknown>
  return [...new Set([...Object.keys(left), ...Object.keys(right)])].every(
    (key) => INTERACTION_DATA_KEYS.has(key) || Object.is(left[key], right[key]),
  )
}

const isSameGraphNode = (a: Node, b: Node) =>
  a === b ||
  (a.id === b.id &&
    a.type === b.type &&
    a.parentId === b.parentId &&
    a.width === b.width &&
    a.height === b.height &&
    isSameNodeData(a.data, b.data))

const isSameGraphEdge = (a: Edge, b: Edge) =>
  a === b ||
  (a.id === b.id &&
    a.source === b.source &&
    a.target === b.target &&
    a.sourceHandle === b.sourceHandle &&
    a.targetHandle === b.targetHandle)

const isSameList = <T>(a: T[], b: T[], isSame: (a: T, b: T) => boolean) =>
  a === b || (a.length === b.length && a.every((item, index) => isSame(item, b[index]!)))

// Available variables are listed by the horizontal order of their nodes.
const getHorizontalOrder = (nodes: Node[]) =>
  [...nodes].sort((a, b) => a.position.x - b.position.x).map((node) => node.id)

const isSameWorkflowGraph = (a: WorkflowGraph, b: WorkflowGraph) =>
  isSameList(a.edges, b.edges, isSameGraphEdge) &&
  isSameList(a.nodes, b.nodes, isSameGraphNode) &&
  (a.nodes === b.nodes ||
    isSameList(getHorizontalOrder(a.nodes), getHorizontalOrder(b.nodes), Object.is))

type PublishedGraph = Pick<ReactFlowState, 'nodeInternals' | 'edges'> & { graph: WorkflowGraph }

// Every subscriber selects on each store change, including every frame of a pan or a drag. They
// share one comparison per change. `getNodes` is created once per store, so it identifies the store.
const publishedGraphs = new WeakMap<ReactFlowState['getNodes'], PublishedGraph>()
const selectWorkflowGraph = ({ getNodes, nodeInternals, edges }: ReactFlowState): WorkflowGraph => {
  const published = publishedGraphs.get(getNodes)
  if (published?.nodeInternals === nodeInternals && published.edges === edges)
    return published.graph

  const next: WorkflowGraph = { nodes: getNodes(), edges }
  const graph = published && isSameWorkflowGraph(published.graph, next) ? published.graph : next
  publishedGraphs.set(getNodes, { nodeInternals, edges, graph })
  return graph
}

/**
 * The graph for rendering, without the node metadata that branch queries need.
 *
 * It ignores pointer interactions, so moving, hovering or selecting a node does not update it. Node
 * positions can be out of date: read them from the React Flow store when they are needed.
 */
export const useWorkflowGraphSnapshot = () => useReactFlowStore(selectWorkflowGraph)

/** Graph queries over nodes and connections that the caller already subscribes to. */
export const useWorkflowGraphQueries = (nodes: Node[], edges: WorkflowConnections) => {
  const { nodesMap } = useNodesMetaData()

  return useMemo(
    () => createWorkflowGraphQueries(() => ({ nodes, edges }), nodesMap),
    [nodes, edges, nodesMap],
  )
}

/**
 * Graph queries for rendering. They read a subscribed snapshot, so the component updates with the
 * graph, and they change identity with it, so memoized results are recomputed.
 *
 * In event handlers use `useWorkflow`, whose stable functions read the latest graph when called.
 */
export const useWorkflowGraph = () => {
  const { nodes, edges } = useWorkflowGraphSnapshot()

  return useWorkflowGraphQueries(nodes, edges)
}

/**
 * Graph operations for event handlers. The functions are stable and read the store when called, so
 * their results must not be rendered; use `useWorkflowGraph` for that.
 */
export const useWorkflow = () => {
  const collaborativeWorkflow = useCollaborativeWorkflow()
  const { getAvailableBlocks } = useAvailableBlocks()
  const { nodesMap } = useNodesMetaData()
  const queries = useMemo(
    () => createWorkflowGraphQueries(collaborativeWorkflow.getState, nodesMap),
    [collaborativeWorkflow, nodesMap],
  )
  const { getAfterNodesInSameBranch } = queries

  const handleOutVarRenameChange = useCallback(
    (nodeId: string, oldValeSelector: ValueSelector, newVarSelector: ValueSelector) => {
      const { nodes: allNodes, setNodes } = collaborativeWorkflow.getState()
      const affectedNodes = findUsedVarNodes(oldValeSelector, allNodes)
      if (affectedNodes.length > 0) {
        const affectedIds = new Set(affectedNodes.map((n) => n.id))
        const newNodes = allNodes.map((node) => {
          if (affectedIds.has(node.id)) return updateNodeVars(node, oldValeSelector, newVarSelector)

          return node
        })
        setNodes(newNodes)
      }
    },
    [collaborativeWorkflow],
  )

  const isVarUsedInNodes = useCallback(
    (varSelector: ValueSelector) => {
      const nodeId = varSelector[0]
      const afterNodes = getAfterNodesInSameBranch(nodeId!)
      const effectNodes = findUsedVarNodes(varSelector, afterNodes)
      return effectNodes.length > 0
    },
    [getAfterNodesInSameBranch],
  )

  const removeUsedVarInNodes = useCallback(
    (varSelector: ValueSelector) => {
      const nodeId = varSelector[0]
      const { nodes, setNodes } = collaborativeWorkflow.getState()
      const afterNodes = getAfterNodesInSameBranch(nodeId!)
      const effectNodes = findUsedVarNodes(varSelector, afterNodes)
      if (effectNodes.length > 0) {
        const effectIds = new Set(effectNodes.map((n) => n.id))
        const newNodes = nodes.map((node) => {
          if (effectIds.has(node.id)) return updateNodeVars(node, varSelector, [])

          return node
        })
        setNodes(newNodes)
      }
    },
    [getAfterNodesInSameBranch, collaborativeWorkflow],
  )

  const validateGraphConnection = useCallback(
    ({ source, target }: Connection, { nodes, edges }: { nodes: Node[]; edges: Edge[] }) => {
      const { nodeMap, outgoersMap } = buildWorkflowGraphIndex(nodes, edges)
      const sourceNode = source ? nodeMap.get(source) : undefined
      const targetNode = target ? nodeMap.get(target) : undefined
      if (!sourceNode || !targetNode) return false

      if (sourceNode.type === CUSTOM_NOTE_NODE || targetNode.type === CUSTOM_NOTE_NODE) return false

      if (sourceNode.parentId !== targetNode.parentId) return false

      const sourceNodeCatalogType = getNodeCatalogType(sourceNode.data)
      const targetNodeCatalogType = getNodeCatalogType(targetNode.data)
      const sourceNodeAvailableNextNodes = getAvailableBlocks(
        sourceNodeCatalogType,
        !!sourceNode.parentId,
      ).availableNextBlocks
      const targetNodeAvailablePrevNodes = getAvailableBlocks(
        targetNodeCatalogType,
        !!targetNode.parentId,
      ).availablePrevBlocks

      if (!includesConnectionBlock(sourceNodeAvailableNextNodes, targetNodeCatalogType))
        return false

      if (!includesConnectionBlock(targetNodeAvailablePrevNodes, sourceNodeCatalogType))
        return false

      const visited = new Set<string>()
      const hasCycle = (node: Node): boolean => {
        if (visited.has(node.id)) return false
        visited.add(node.id)

        const outgoers = outgoersMap.get(node.id)
        if (!outgoers?.length) return false
        for (const outgoer of outgoers) {
          if (outgoer.id === source) return true
          if (hasCycle(outgoer)) return true
        }
        return false
      }

      return !hasCycle(targetNode)
    },
    [getAvailableBlocks],
  )
  const isValidConnection = useCallback(
    (connection: Connection) =>
      validateGraphConnection(connection, collaborativeWorkflow.getState()),
    [collaborativeWorkflow, validateGraphConnection],
  )

  const getNode = useCallback(
    (nodeId?: string) => {
      const { nodes } = collaborativeWorkflow.getState()

      return nodes.find((node) => node.id === nodeId) || getWorkflowEntryNode(nodes)
    },
    [collaborativeWorkflow],
  )

  return {
    ...queries,
    handleOutVarRenameChange,
    isVarUsedInNodes,
    removeUsedVarInNodes,
    isValidConnection,
    validateGraphConnection,
    getNode,
  }
}

export const useWorkflowReadOnly = () => {
  const workflowStore = useWorkflowStore()
  const isWorkflowRunning = useStore(
    (s) => s.workflowRunningData?.result.status === WorkflowRunningStatus.Running,
  )
  const canvasReadOnly = useStore((s) => s.canvasReadOnly)

  const getWorkflowReadOnly = useCallback(() => {
    const { canvasReadOnly, workflowRunningData } = workflowStore.getState()

    return canvasReadOnly || workflowRunningData?.result.status === WorkflowRunningStatus.Running
  }, [workflowStore])

  return {
    workflowReadOnly: canvasReadOnly || isWorkflowRunning,
    getWorkflowReadOnly,
  }
}

const isDraftReadOnly = (state: WorkflowState, canEdit: boolean) =>
  !canEdit || state.canvasReadOnly || !!state.historyWorkflowData || state.isRestoring

const areNodesReadOnly = (state: WorkflowState, canEdit: boolean) => {
  const status = state.workflowRunningData?.result.status
  return (
    isDraftReadOnly(state, canEdit) ||
    status === WorkflowRunningStatus.Running ||
    status === WorkflowRunningStatus.Paused
  )
}

const useNodesReadOnlyBase = (canEdit: boolean) => {
  const workflowStore = useWorkflowStore()
  const nodesReadOnly = useStore((state) => areNodesReadOnly(state, canEdit))
  const getNodesReadOnly = useCallback(
    () => areNodesReadOnly(workflowStore.getState(), canEdit),
    [workflowStore, canEdit],
  )
  const getDraftReadOnly = useCallback(
    () => isDraftReadOnly(workflowStore.getState(), canEdit),
    [workflowStore, canEdit],
  )

  return { nodesReadOnly, getNodesReadOnly, getDraftReadOnly }
}

export const useNodesReadOnlyByCanEdit = (canEdit: boolean) => {
  return useNodesReadOnlyBase(canEdit)
}

export const useNodesReadOnly = () => {
  const canEdit = useHooksStore((s) => s.accessControl.canEdit)

  return useNodesReadOnlyBase(canEdit)
}

const useIsChildNode = (parentId: string) => {
  const { nodes } = useWorkflowGraphSnapshot()

  return useCallback(
    (nodeId: string) => nodes.find((node) => node.id === nodeId)?.parentId === parentId,
    [nodes, parentId],
  )
}

export const useIsNodeInIteration = (iterationId: string) => ({
  isNodeInIteration: useIsChildNode(iterationId),
})

export const useIsNodeInLoop = (loopId: string) => ({ isNodeInLoop: useIsChildNode(loopId) })
