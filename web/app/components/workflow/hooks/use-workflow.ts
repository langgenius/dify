import type { Connection } from 'reactflow'
import type { IterationNodeType } from '../nodes/iteration/types'
import type { LoopNodeType } from '../nodes/loop/types'
import type { Edge, Node, ValueSelector } from '../types'
import { useCallback } from 'react'
import { CUSTOM_ITERATION_START_NODE } from '@/app/components/workflow/nodes/iteration-start/constants'
import { CUSTOM_LOOP_START_NODE } from '@/app/components/workflow/nodes/loop-start/constants'
import { SUPPORT_OUTPUT_VARS_NODE } from '../constants'
import { useHooksStore } from '../hooks-store/store'
import {
  findUsedVarNodes,
  getNodeOutputVars,
  updateNodeVars,
} from '../nodes/_base/components/variable/utils'
import { CUSTOM_NOTE_NODE } from '../note-node/constants'
import { useStore, useWorkflowStore } from '../store/workflow'
import { BlockEnum, WorkflowRunningStatus } from '../types'
import { getNodeCatalogType } from '../utils/node'
import { getWorkflowEntryNode, isWorkflowEntryNode } from '../utils/workflow-entry'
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
  const nodeOrder = new Map<string, number>()
  for (let i = 0; i < nodes.length; i++) {
    const node = nodes[i]!
    nodeMap.set(node.id, node)
    nodeOrder.set(node.id, i)
  }

  const incomersMap = new Map<string, Node[]>()
  const outgoersMap = new Map<string, Node[]>()
  const incomerSets = new Map<string, Set<string>>()
  const outgoerSets = new Map<string, Set<string>>()

  for (let i = 0; i < edges.length; i++) {
    const edge = edges[i]!
    const sourceNode = nodeMap.get(edge.source)
    const targetNode = nodeMap.get(edge.target)
    if (!sourceNode || !targetNode) continue

    let outSet = outgoerSets.get(edge.source)
    if (!outSet) {
      outSet = new Set()
      outgoerSets.set(edge.source, outSet)
    }
    if (!outSet.has(edge.target)) {
      outSet.add(edge.target)
      let outList = outgoersMap.get(edge.source)
      if (!outList) {
        outList = []
        outgoersMap.set(edge.source, outList)
      }
      outList.push(targetNode)
    }

    let inSet = incomerSets.get(edge.target)
    if (!inSet) {
      inSet = new Set()
      incomerSets.set(edge.target, inSet)
    }
    if (!inSet.has(edge.source)) {
      inSet.add(edge.source)
      let inList = incomersMap.get(edge.target)
      if (!inList) {
        inList = []
        incomersMap.set(edge.target, inList)
      }
      inList.push(sourceNode)
    }
  }

  // Match ReactFlow's getIncomers/getOutgoers neighbor order (nodes array order).
  const byNodeOrder = (a: Node, b: Node) => (nodeOrder.get(a.id) ?? 0) - (nodeOrder.get(b.id) ?? 0)
  incomersMap.forEach((list) => {
    if (list.length > 1) list.sort(byNodeOrder)
  })
  outgoersMap.forEach((list) => {
    if (list.length > 1) list.sort(byNodeOrder)
  })

  return { nodeMap, incomersMap, outgoersMap }
}

const getDirectIncomers = (nodeId: string, nodes: Node[], edges: Edge[]): Node[] => {
  const incomerIds = new Set<string>()
  for (let i = 0; i < edges.length; i++) {
    const edge = edges[i]!
    if (edge.target === nodeId) incomerIds.add(edge.source)
  }
  if (!incomerIds.size) return []
  return nodes.filter((node) => incomerIds.has(node.id))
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
      const parentList = getBeforeNodesInSameBranchFromIndex(parentNode.id, index)
      for (let i = 0; i < parentList.length; i++) {
        const item = parentList[i]!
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
    for (let i = 0; i < incomers.length; i++) {
      const node = incomers[i]!
      if (!seen.has(node.id)) {
        seen.add(node.id)
        list.push(node)
        traverse(node)
      }
    }
  }
  traverse(currentNode)

  if (!list.length) return []

  const result: Node[] = []
  for (let i = list.length - 1; i >= 0; i--) {
    const item = list[i]!
    if (SUPPORT_OUTPUT_VARS_SET.has(item.data.type)) result.push(item)
  }
  return result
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
      const currentNode = nodes.find((node) => node.id === nodeId)
      return currentNode
    },
    [collaborativeWorkflow],
  )

  const getTreeLeafNodes = useCallback(
    (nodeId: string) => {
      const { nodes, edges } = collaborativeWorkflow.getState()
      const { nodeMap, outgoersMap } = buildWorkflowGraphIndex(nodes, edges)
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
          for (let i = 0; i < outgoers.length; i++) {
            preOrder(outgoers[i]!)
          }
        } else if (!added.has(root.id)) {
          added.add(root.id)
          list.push(root)
        }
      }

      for (let i = 0; i < startNodes.length; i++) {
        preOrder(startNodes[i]!)
      }

      const incomers = getDirectIncomers(nodeId, nodes, edges)
      for (let i = 0; i < incomers.length; i++) {
        const incomer = incomers[i]!
        if (!added.has(incomer.id)) {
          added.add(incomer.id)
          list.push(incomer)
        }
      }

      return list.filter((item) => SUPPORT_OUTPUT_VARS_SET.has(item.data.type))
    },
    [collaborativeWorkflow, nodesMap],
  )

  const getBeforeNodesInSameBranch = useCallback(
    (nodeId: string, newNodes?: Node[], newEdges?: Edge[]) => {
      const { nodes: oldNodes, edges } = collaborativeWorkflow.getState()
      const nodes = newNodes || oldNodes
      const targetEdges = newEdges || edges
      const index = buildWorkflowGraphIndex(nodes, targetEdges)
      return getBeforeNodesInSameBranchFromIndex(nodeId, index)
    },
    [collaborativeWorkflow],
  )

  const getBeforeNodesInSameBranchIncludeParent = useCallback(
    (nodeId: string, newNodes?: Node[], newEdges?: Edge[]) => {
      const { nodes: allNodes, edges } = collaborativeWorkflow.getState()
      const nodes = newNodes || allNodes
      const targetEdges = newEdges || edges
      const index = buildWorkflowGraphIndex(nodes, targetEdges)
      const beforeNodes = getBeforeNodesInSameBranchFromIndex(nodeId, index)
      const node = index.nodeMap.get(nodeId)
      const parentNode = node?.parentId ? index.nodeMap.get(node.parentId) : undefined
      if (parentNode) beforeNodes.push(parentNode)

      return beforeNodes
    },
    [collaborativeWorkflow],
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
        for (let i = 0; i < outgoers.length; i++) {
          const node = outgoers[i]!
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
      return getDirectIncomers(nodeId, nodes, edges)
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

  const isFromStartNode = useCallback(
    (nodeId: string) => {
      const { nodes, edges } = collaborativeWorkflow.getState()
      const { nodeMap, incomersMap } = buildWorkflowGraphIndex(nodes, edges)
      const currentNode = nodeMap.get(nodeId)

      if (!currentNode) return false

      if (isWorkflowEntryNode(currentNode.data.type)) return true

      const visited = new Set<string>([currentNode.id])
      const stack: Node[] = [currentNode]
      while (stack.length > 0) {
        const node = stack.pop()!
        const previousNodes = incomersMap.get(node.id)
        if (!previousNodes?.length) continue
        for (let i = 0; i < previousNodes.length; i++) {
          const prevNode = previousNodes[i]!
          if (isWorkflowEntryNode(prevNode.data.type)) return true
          if (!visited.has(prevNode.id)) {
            visited.add(prevNode.id)
            stack.push(prevNode)
          }
        }
      }

      return false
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

  const isNodeVarsUsedInNodes = useCallback(
    (node: Node, isChatflow: boolean) => {
      const outputVars = getNodeOutputVars(node, isChatflow)
      if (!outputVars.length) return false
      const afterNodes = getAfterNodesInSameBranch(node.id)
      const isUsed = outputVars.some((varSelector) => {
        const targetAfterNodes =
          varSelector[0] === node.id ? afterNodes : getAfterNodesInSameBranch(varSelector[0]!)
        return findUsedVarNodes(varSelector, targetAfterNodes).length > 0
      })
      return isUsed
    },
    [getAfterNodesInSameBranch],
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
            for (let i = 0; i < incomers.length; i++) {
              traverse(incomers[i]!)
            }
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
        for (let i = 0; i < outgoers.length; i++) {
          const outgoer = outgoers[i]!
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
    isNodeVarsUsedInNodes,
    isValidConnection,
    getBeforeNodeById,
    getIterationNodeChildren,
    getLoopNodeChildren,
    getRootNodesById,
    getStartNodes,
    isFromStartNode,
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
