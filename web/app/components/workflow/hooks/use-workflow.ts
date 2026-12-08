import type { Connection } from 'reactflow'
import type { IterationNodeType } from '../nodes/iteration/types'
import type { LoopNodeType } from '../nodes/loop/types'
import type { Edge, Node, ValueSelector } from '../types'
import { useCallback } from 'react'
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

type WorkflowGraphIndex = {
  nodeMap: Map<string, Node>
  incomersMap: Map<string, Node[]>
  outgoersMap: Map<string, Node[]>
}

const buildWorkflowGraphIndex = (nodes: Node[], edges: Edge[]): WorkflowGraphIndex => {
  const nodeMap = new Map<string, Node>()
  for (const node of nodes) nodeMap.set(node.id, node)

  const targetIdsBySource = new Map<string, Set<string>>()
  const sourceIdsByTarget = new Map<string, Set<string>>()

  for (const edge of edges) {
    let targets = targetIdsBySource.get(edge.source)
    if (!targets) {
      targets = new Set()
      targetIdsBySource.set(edge.source, targets)
    }
    targets.add(edge.target)

    let sources = sourceIdsByTarget.get(edge.target)
    if (!sources) {
      sources = new Set()
      sourceIdsByTarget.set(edge.target, sources)
    }
    sources.add(edge.source)
  }

  const incomersMap = new Map<string, Node[]>()
  const outgoersMap = new Map<string, Node[]>()

  // Walking `nodes` in array order populates both neighbor lists in exact `nodes` order
  // (matching ReactFlow's getIncomers/getOutgoers without a separate sort pass).
  for (const node of nodes) {
    const targets = targetIdsBySource.get(node.id)
    if (targets) {
      for (const targetId of targets) {
        let incomers = incomersMap.get(targetId)
        if (!incomers) {
          incomers = []
          incomersMap.set(targetId, incomers)
        }
        incomers.push(node)
      }
    }

    const sources = sourceIdsByTarget.get(node.id)
    if (sources) {
      for (const sourceId of sources) {
        let outgoers = outgoersMap.get(sourceId)
        if (!outgoers) {
          outgoers = []
          outgoersMap.set(sourceId, outgoers)
        }
        outgoers.push(node)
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

export const useWorkflow = () => {
  const collaborativeWorkflow = useCollaborativeWorkflow()
  const { getAvailableBlocks } = useAvailableBlocks()
  const { nodesMap } = useNodesMetaData()

  const getNodeById = useCallback(
    (nodeId: string) => {
      const { nodes } = collaborativeWorkflow.getState()
      return nodes.find((node) => node.id === nodeId)
    },
    [collaborativeWorkflow],
  )

  const getTreeLeafNodes = useCallback(
    (nodeId: string) => {
      const { nodes, edges } = collaborativeWorkflow.getState()
      const { nodeMap, incomersMap, outgoersMap } = buildWorkflowGraphIndex(nodes, edges)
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
    },
    [collaborativeWorkflow, nodesMap],
  )

  const resolveBeforeNodes = useCallback(
    (nodeId: string, newNodes?: Node[], newEdges?: Edge[]) => {
      const { nodes: storedNodes, edges: storedEdges } = collaborativeWorkflow.getState()
      const index = buildWorkflowGraphIndex(newNodes || storedNodes, newEdges || storedEdges)
      return {
        beforeNodes: getBeforeNodesInSameBranchFromIndex(nodeId, index),
        index,
      }
    },
    [collaborativeWorkflow],
  )

  const getBeforeNodesInSameBranch = useCallback(
    (nodeId: string, newNodes?: Node[], newEdges?: Edge[]) =>
      resolveBeforeNodes(nodeId, newNodes, newEdges).beforeNodes,
    [resolveBeforeNodes],
  )

  const getBeforeNodesInSameBranchIncludeParent = useCallback(
    (nodeId: string, newNodes?: Node[], newEdges?: Edge[]) => {
      const { beforeNodes, index } = resolveBeforeNodes(nodeId, newNodes, newEdges)
      const node = index.nodeMap.get(nodeId)
      const parentNode = node?.parentId ? index.nodeMap.get(node.parentId) : undefined
      if (parentNode) beforeNodes.push(parentNode)

      return beforeNodes
    },
    [resolveBeforeNodes],
  )

  const getAfterNodesInSameBranch = useCallback(
    (nodeId: string) => {
      const { nodes, edges } = collaborativeWorkflow.getState()
      const { nodeMap, outgoersMap } = buildWorkflowGraphIndex(nodes, edges)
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
    },
    [collaborativeWorkflow],
  )

  const getBeforeNodeById = useCallback(
    (nodeId: string) => {
      const { nodes, edges } = collaborativeWorkflow.getState()
      return buildWorkflowGraphIndex(nodes, edges).incomersMap.get(nodeId) ?? []
    },
    [collaborativeWorkflow],
  )

  const getIterationNodeChildren = useCallback(
    (nodeId: string) => {
      const { nodes } = collaborativeWorkflow.getState()

      return nodes.filter((node) => node.parentId === nodeId)
    },
    [collaborativeWorkflow],
  )

  const getLoopNodeChildren = useCallback(
    (nodeId: string) => {
      const { nodes } = collaborativeWorkflow.getState()

      return nodes.filter((node) => node.parentId === nodeId)
    },
    [collaborativeWorkflow],
  )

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

  const getRootNodesById = useCallback(
    (nodeId: string) => {
      const { nodes, edges } = collaborativeWorkflow.getState()
      const { nodeMap, incomersMap } = buildWorkflowGraphIndex(nodes, edges)

      const rootNodes: Node[] = []
      const addedRoots = new Set<string>()
      const visited = new Set<string>()

      const collect = (targetId: string) => {
        const currentNode = nodeMap.get(targetId)
        if (!currentNode) return

        if (currentNode.parentId && nodeMap.has(currentNode.parentId)) {
          collect(currentNode.parentId)
        }

        const traverse = (root: Node) => {
          if (visited.has(root.id)) return
          visited.add(root.id)
          const incomers = incomersMap.get(root.id)
          if (incomers?.length) {
            for (const incomer of incomers) traverse(incomer)
          } else if (!addedRoots.has(root.id)) {
            addedRoots.add(root.id)
            rootNodes.push(root)
          }
        }
        traverse(currentNode)
      }

      collect(nodeId)
      return rootNodes
    },
    [collaborativeWorkflow],
  )

  const getStartNodes = useCallback(
    (nodes: Node[], currentNode?: Node) => {
      const { id, parentId } = currentNode || {}
      let startNodes: Node[] = []

      if (parentId) {
        const parentNode = nodes.find((node) => node.id === parentId)
        if (!parentNode) throw new Error('Parent node not found')

        const startNode = nodes.find(
          (node) => node.id === (parentNode.data as IterationNodeType | LoopNodeType).start_node_id,
        )
        if (startNode) startNodes = [startNode]
      } else {
        startNodes = nodes.filter((node) => nodesMap?.[node.data.type]?.metaData.isStart) || []
      }

      if (!startNodes.length) startNodes = getRootNodesById(id || '')

      return startNodes
    },
    [nodesMap, getRootNodesById],
  )

  const isValidConnection = useCallback(
    ({ source, sourceHandle: _sourceHandle, target }: Connection) => {
      const { nodes, edges } = collaborativeWorkflow.getState()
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
    [collaborativeWorkflow, getAvailableBlocks],
  )

  const getNode = useCallback(
    (nodeId?: string) => {
      const { nodes } = collaborativeWorkflow.getState()

      return nodes.find((node) => node.id === nodeId) || getWorkflowEntryNode(nodes)
    },
    [collaborativeWorkflow],
  )

  return {
    getNodeById,
    getTreeLeafNodes,
    getBeforeNodesInSameBranch,
    getBeforeNodesInSameBranchIncludeParent,
    getAfterNodesInSameBranch,
    handleOutVarRenameChange,
    isVarUsedInNodes,
    removeUsedVarInNodes,
    isValidConnection,
    getBeforeNodeById,
    getIterationNodeChildren,
    getLoopNodeChildren,
    getRootNodesById,
    getStartNodes,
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

const useNodesReadOnlyBase = (canEdit: boolean) => {
  const workflowStore = useWorkflowStore()
  const canvasReadOnly = useStore((s) => s.canvasReadOnly)
  const isWorkflowRunningOrPaused = useStore((s) => {
    const status = s.workflowRunningData?.result.status
    return status === WorkflowRunningStatus.Running || status === WorkflowRunningStatus.Paused
  })
  const hasHistoryWorkflowData = useStore((s) => !!s.historyWorkflowData)
  const isRestoring = useStore((s) => s.isRestoring)

  const getNodesReadOnly = useCallback((): boolean => {
    const { workflowRunningData, historyWorkflowData, isRestoring, canvasReadOnly } =
      workflowStore.getState()

    return !!(
      canvasReadOnly ||
      !canEdit ||
      workflowRunningData?.result.status === WorkflowRunningStatus.Running ||
      workflowRunningData?.result.status === WorkflowRunningStatus.Paused ||
      historyWorkflowData ||
      isRestoring
    )
  }, [workflowStore, canEdit])

  return {
    nodesReadOnly: !!(
      canvasReadOnly ||
      !canEdit ||
      isWorkflowRunningOrPaused ||
      hasHistoryWorkflowData ||
      isRestoring
    ),
    getNodesReadOnly,
  }
}

export const useNodesReadOnlyByCanEdit = (canEdit: boolean) => {
  return useNodesReadOnlyBase(canEdit)
}

export const useNodesReadOnly = () => {
  const canEdit = useHooksStore((s) => s.accessControl.canEdit)

  return useNodesReadOnlyBase(canEdit)
}

export const useIsNodeInIteration = (iterationId: string) => {
  const collaborativeWorkflow = useCollaborativeWorkflow()

  const isNodeInIteration = useCallback(
    (nodeId: string) => {
      const { nodes } = collaborativeWorkflow.getState()
      const node = nodes.find((node) => node.id === nodeId)

      if (!node) return false

      if (node.parentId === iterationId) return true

      return false
    },
    [iterationId, collaborativeWorkflow],
  )
  return {
    isNodeInIteration,
  }
}

export const useIsNodeInLoop = (loopId: string) => {
  const collaborativeWorkflow = useCollaborativeWorkflow()

  const isNodeInLoop = useCallback(
    (nodeId: string) => {
      const { nodes } = collaborativeWorkflow.getState()
      const node = nodes.find((node) => node.id === nodeId)

      if (!node) return false

      if (node.parentId === loopId) return true

      return false
    },
    [loopId, collaborativeWorkflow],
  )
  return {
    isNodeInLoop,
  }
}
