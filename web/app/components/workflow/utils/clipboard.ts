import type { EditorResource } from '../editor-resource/resource'
import type { AvailableNodesMetaData } from '../hooks-store/store'
import type { HumanInputInsertionBlocker } from '../nodes/human-input-v2/migration/policy'
import type { IterationNodeType } from '../nodes/iteration/types'
import type { LoopNodeType } from '../nodes/loop/types'
import type { Edge, Node } from '../types'
import { produce } from 'immer'
import { NESTED_ELEMENT_Z_INDEX } from '../constants'
import { getNodeUsedVars, updateNodeVars } from '../nodes/_base/components/variable/node-used-vars'
import { getHumanInputNodesInsertionBlocker } from '../nodes/human-input-v2/migration/policy'
import { CUSTOM_ITERATION_START_NODE } from '../nodes/iteration-start/constants'
import { CUSTOM_LOOP_START_NODE } from '../nodes/loop-start/constants'
import { getTransferredToolData } from '../nodes/tool/authorization-config'
import { CUSTOM_NOTE_NODE } from '../note-node/constants'
import { BlockEnum } from '../types'
import {
  generateNewNode,
  genNewNodeTitleFromOld,
  getNestedNodePosition,
  getNodeCatalogType,
  getTopLeftNodePosition,
} from './node'

const WORKFLOW_CLIPBOARD_KIND = 'dify-workflow-clipboard'

type WorkflowClipboardPayload = {
  kind: string
  version: string
  nodes: Node[]
  edges: Edge[]
}

type WorkflowClipboardData = {
  nodes: Node[]
  edges: Edge[]
}

type WorkflowClipboardReadResult = WorkflowClipboardData & {
  sourceVersion?: string
  isVersionMismatch: boolean
}

export type WorkflowClipboardApplyInput = WorkflowClipboardData & {
  isVersionMismatch?: boolean
}

type BuildPastedWorkflowGraphParams = {
  clipboardData: WorkflowClipboardApplyInput
  nodes: Node[]
  edges: Edge[]
  targetPosition: { x: number; y: number }
  nodesMetaDataMap?: AvailableNodesMetaData['nodesMap']
  resourceKind: EditorResource['kind']
  isChatflow: boolean
  copyIterationChildren?: (
    nodeId: string,
    newNodeId: string,
    idMapping: Record<string, string>,
  ) => { copyChildren: Node[]; newIdMapping: Record<string, string> }
  copyLoopChildren?: (
    nodeId: string,
    newNodeId: string,
    idMapping: Record<string, string>,
  ) => { copyChildren: Node[]; newIdMapping: Record<string, string> }
  preparePastedNodeData?: (node: Node) => void
}

type WorkflowClipboardApplyResult =
  | { status: 'empty'; hasCompatibilityWarning: boolean }
  | { status: 'blocked'; blocker: HumanInputInsertionBlocker }
  | {
      status: 'ready'
      nodes: Node[]
      edges: Edge[]
      pastedNodes: Node[]
      pastedEdges: Edge[]
      acceptedClipboardData: WorkflowClipboardData
      hasCompatibilityWarning: boolean
    }

const emptyClipboardData: WorkflowClipboardData = {
  nodes: [],
  edges: [],
}

const emptyClipboardReadResult: WorkflowClipboardReadResult = {
  ...emptyClipboardData,
  isVersionMismatch: false,
}

// Keep this list aligned with availableBlocksFilter(inContainer) in use-available-blocks.ts.
const COMMON_NESTED_DISALLOW_PASTE_NODES: BlockEnum[] = [
  BlockEnum.End,
  BlockEnum.Iteration,
  BlockEnum.Loop,
  BlockEnum.DataSource,
  BlockEnum.KnowledgeBase,
]

const NON_CHATFLOW_MEMORY_NODE_TYPES: BlockEnum[] = [
  BlockEnum.LLM,
  BlockEnum.QuestionClassifier,
  BlockEnum.ParameterExtractor,
  BlockEnum.Agent,
]

const isNodeArray = (value: unknown): value is Node[] => Array.isArray(value)
const isEdgeArray = (value: unknown): value is Edge[] => Array.isArray(value)
const isPlainObject = (value: unknown): value is Record<string, unknown> =>
  value !== null && typeof value === 'object' && !Array.isArray(value)

const isNodeCopyable = (
  node: Node,
  nodesMetaDataMap?: AvailableNodesMetaData['nodesMap'],
): boolean => {
  if (node.type === CUSTOM_ITERATION_START_NODE || node.type === CUSTOM_LOOP_START_NODE) {
    return false
  }

  if (
    node.data.type === BlockEnum.Start ||
    node.data.type === BlockEnum.LoopEnd ||
    node.data.type === BlockEnum.KnowledgeBase ||
    node.data.type === BlockEnum.DataSourceEmpty
  ) {
    return false
  }

  if (node.type === CUSTOM_NOTE_NODE) return true

  const nodeMeta = nodesMetaDataMap?.[getNodeCatalogType(node.data)]
  if (!nodeMeta) return false

  return !nodeMeta.metaData.isSingleton
}

export const collectWorkflowClipboardData = ({
  nodes,
  edges,
  nodeId,
  nodesMetaDataMap,
}: {
  nodes: Node[]
  edges: Edge[]
  nodeId?: string
  nodesMetaDataMap?: AvailableNodesMetaData['nodesMap']
}): WorkflowClipboardData => {
  let nodesToCopy: Node[] = []

  if (nodeId) {
    const nodeToCopy = nodes.find(
      (node) => node.id === nodeId && isNodeCopyable(node, nodesMetaDataMap),
    )
    if (nodeToCopy) nodesToCopy = [nodeToCopy]
  } else {
    const bundledNodes = nodes.filter((node) => {
      if (!node.data._isBundled) return false

      if (!isNodeCopyable(node, nodesMetaDataMap)) return false

      if (node.type === CUSTOM_NOTE_NODE) return true
      return !node.data.isInIteration && !node.data.isInLoop
    })

    if (bundledNodes.length) {
      nodesToCopy = bundledNodes
    } else {
      const selectedNodes = nodes.filter(
        (node) => node.data.selected && isNodeCopyable(node, nodesMetaDataMap),
      )

      if (selectedNodes.length) nodesToCopy = selectedNodes
    }
  }

  if (!nodesToCopy.length) return emptyClipboardData

  const copiedNodesMap = new Map(nodesToCopy.map((node) => [node.id, node]))
  const queue = nodesToCopy
    .filter((node) => node.data.type === BlockEnum.Iteration || node.data.type === BlockEnum.Loop)
    .map((node) => node.id)

  while (queue.length) {
    const parentId = queue.shift()!
    nodes.forEach((node) => {
      if (node.parentId !== parentId || copiedNodesMap.has(node.id)) return

      copiedNodesMap.set(node.id, node)
      if (node.data.type === BlockEnum.Iteration || node.data.type === BlockEnum.Loop)
        queue.push(node.id)
    })
  }

  const copiedNodes = [...copiedNodesMap.values()]
  const copiedNodeIds = new Set(copiedNodes.map((node) => node.id))
  const copiedEdges = edges.filter(
    (edge) => copiedNodeIds.has(edge.source) && copiedNodeIds.has(edge.target),
  )

  return {
    nodes: copiedNodes,
    edges: copiedEdges,
  }
}

const sanitizeClipboardValueByDefault = (
  defaultValue: unknown,
  incomingValue: unknown,
): unknown => {
  if (defaultValue === undefined) return incomingValue

  if (Array.isArray(defaultValue))
    return Array.isArray(incomingValue) ? incomingValue : [...defaultValue]

  if (isPlainObject(defaultValue)) {
    if (!isPlainObject(incomingValue)) {
      return Object.fromEntries(
        Object.entries(defaultValue).map(([key, value]) => [
          key,
          sanitizeClipboardValueByDefault(value, undefined),
        ]),
      )
    }

    const merged: Record<string, unknown> = {}
    const keys = new Set([...Object.keys(defaultValue), ...Object.keys(incomingValue)])

    keys.forEach((key) => {
      const hasDefault = Object.hasOwn(defaultValue, key)
      const hasIncoming = Object.hasOwn(incomingValue, key)
      if (hasDefault && hasIncoming) {
        merged[key] = sanitizeClipboardValueByDefault(defaultValue[key], incomingValue[key])
        return
      }

      if (hasIncoming) {
        merged[key] = incomingValue[key]
        return
      }

      merged[key] = sanitizeClipboardValueByDefault(defaultValue[key], undefined)
    })

    return merged
  }

  if (typeof defaultValue === 'number')
    return typeof incomingValue === 'number' && Number.isFinite(incomingValue)
      ? incomingValue
      : defaultValue

  return typeof incomingValue === typeof defaultValue ? incomingValue : defaultValue
}

const isClipboardValueCompatibleWithDefault = (
  defaultValue: unknown,
  incomingValue: unknown,
): boolean => {
  if (incomingValue === undefined) return true

  if (defaultValue === undefined) return true

  if (Array.isArray(defaultValue)) return Array.isArray(incomingValue)

  if (isPlainObject(defaultValue)) {
    if (!isPlainObject(incomingValue)) return false

    return Object.entries(defaultValue).every(([key, value]) => {
      return isClipboardValueCompatibleWithDefault(value, incomingValue[key])
    })
  }

  if (typeof defaultValue === 'number')
    return typeof incomingValue === 'number' && Number.isFinite(incomingValue)

  return typeof incomingValue === typeof defaultValue
}

const isClipboardNodeStructurallyValid = (value: unknown): value is Node => {
  if (!isPlainObject(value)) return false

  if (typeof value.id !== 'string' || typeof value.type !== 'string') return false

  if (!isPlainObject(value.data) || !isPlainObject(value.position)) return false

  return Number.isFinite(value.position.x) && Number.isFinite(value.position.y)
}

const isClipboardEdgeStructurallyValid = (value: unknown): value is Edge => {
  if (!isPlainObject(value)) return false

  return (
    typeof value.id === 'string' &&
    typeof value.source === 'string' &&
    typeof value.target === 'string'
  )
}

const pruneClipboardNodesWithFilteredAncestors = (
  sourceNodes: Node[],
  candidateNodes: Node[],
): Node[] => {
  const candidateNodeIds = new Set(candidateNodes.map((node) => node.id))
  const filteredRootIds = sourceNodes
    .filter((node) => !candidateNodeIds.has(node.id))
    .map((node) => node.id)

  if (!filteredRootIds.length) return candidateNodes

  const childrenByParent = new Map<string, string[]>()
  sourceNodes.forEach((node) => {
    if (!node.parentId) return

    const children = childrenByParent.get(node.parentId) ?? []
    children.push(node.id)
    childrenByParent.set(node.parentId, children)
  })

  const filteredNodeIds = new Set(filteredRootIds)
  const queue = [...filteredRootIds]

  while (queue.length) {
    const currentNodeId = queue.shift()!
    const children = childrenByParent.get(currentNodeId) ?? []
    children.forEach((childId) => {
      if (filteredNodeIds.has(childId)) return

      filteredNodeIds.add(childId)
      queue.push(childId)
    })
  }

  return candidateNodes.filter((node) => !filteredNodeIds.has(node.id))
}

const getUniquePastedNodeTitle = (sourceTitle: string, reservedTitles: Set<string>) => {
  let titleCandidate = sourceTitle

  while (reservedTitles.has(titleCandidate)) titleCandidate = genNewNodeTitleFromOld(titleCandidate)

  reservedTitles.add(titleCandidate)
  return titleCandidate
}

const getNodeDefaultValueForPaste = (
  node: Node,
  nodesMetaDataMap?: AvailableNodesMetaData['nodesMap'],
) => {
  if (node.type === CUSTOM_NOTE_NODE) return {}

  const nodeMeta = nodesMetaDataMap?.[getNodeCatalogType(node.data)]
  return nodeMeta?.defaultValue
}

const mergePastedNodeData = (
  node: Node,
  nodeDefaultValue: Record<string, unknown> | undefined,
  shouldRunCompatibilityCheck: boolean,
): Record<string, unknown> => {
  if (shouldRunCompatibilityCheck) {
    return sanitizeClipboardValueByDefault(nodeDefaultValue ?? {}, node.data) as Record<
      string,
      unknown
    >
  }

  return {
    ...(node.type !== CUSTOM_NOTE_NODE ? nodeDefaultValue : {}),
    ...node.data,
  }
}

const resolvePastedTitleAndDesc = (mergedData: Record<string, unknown>, node: Node) => ({
  sourceTitle:
    typeof mergedData.title === 'string'
      ? mergedData.title
      : typeof node.data.title === 'string'
        ? node.data.title
        : 'Node',
  sourceDesc:
    typeof mergedData.desc === 'string'
      ? mergedData.desc
      : typeof node.data.desc === 'string'
        ? node.data.desc
        : '',
})

const createCopiedContainerChildren = ({
  copiedChildren,
  containerType,
  newContainerId,
  nodesMetaDataMap,
  shouldRunCompatibilityCheck,
  reservedNodeTitles,
  idMapping,
}: {
  copiedChildren: Node[]
  containerType: typeof BlockEnum.Iteration | typeof BlockEnum.Loop
  newContainerId: string
  nodesMetaDataMap?: AvailableNodesMetaData['nodesMap']
  shouldRunCompatibilityCheck: boolean
  reservedNodeTitles: Set<string>
  idMapping: Record<string, string>
}): Node[] => {
  const newChildren: Node[] = []
  const isIteration = containerType === BlockEnum.Iteration

  copiedChildren.forEach((child, childIndex) => {
    const childType = child.data.type
    const childDefaultValue = getNodeDefaultValueForPaste(child, nodesMetaDataMap)
    if (child.type !== CUSTOM_NOTE_NODE && !childDefaultValue) return

    const mergedChildData = mergePastedNodeData(
      child,
      childDefaultValue as Record<string, unknown> | undefined,
      shouldRunCompatibilityCheck,
    )
    const { sourceTitle, sourceDesc } = resolvePastedTitleAndDesc(mergedChildData, child)

    const { newNode: newChild } = generateNewNode({
      type: child.type,
      data: {
        ...mergedChildData,
        desc: sourceDesc,
        selected: false,
        _isBundled: false,
        _connectedSourceHandleIds: [],
        _connectedTargetHandleIds: [],
        _dimmed: false,
        title: getUniquePastedNodeTitle(sourceTitle, reservedNodeTitles),
        isInIteration: isIteration,
        iteration_id: isIteration ? newContainerId : undefined,
        isInLoop: !isIteration,
        loop_id: !isIteration ? newContainerId : undefined,
        type: childType,
      },
      position: child.position,
      positionAbsolute: child.positionAbsolute,
      parentId: newContainerId,
      extent: child.extent,
      zIndex: NESTED_ELEMENT_Z_INDEX,
    })
    newChild.id = `${newContainerId}${newChild.id + childIndex}`
    idMapping[child.id] = newChild.id
    newChildren.push(newChild)
  })

  return newChildren
}

export const buildPastedWorkflowGraph = ({
  clipboardData,
  nodes,
  edges,
  targetPosition,
  nodesMetaDataMap,
  resourceKind,
  isChatflow,
  copyIterationChildren,
  copyLoopChildren,
  preparePastedNodeData,
}: BuildPastedWorkflowGraphParams): WorkflowClipboardApplyResult => {
  const validatedClipboardElements = clipboardData.nodes.filter(isClipboardNodeStructurallyValid)
  const validatedClipboardEdges = clipboardData.edges.filter(isClipboardEdgeStructurallyValid)

  if (!validatedClipboardElements.length) {
    return { status: 'empty', hasCompatibilityWarning: false }
  }

  const insertionBlocker = getHumanInputNodesInsertionBlocker(nodes, validatedClipboardElements)
  if (insertionBlocker) {
    return { status: 'blocked', blocker: insertionBlocker }
  }

  const shouldRunCompatibilityCheck = Boolean(clipboardData.isVersionMismatch)
  const reservedNodeTitles = new Set(
    nodes
      .map((node) => node.data.title)
      .filter((title): title is string => typeof title === 'string'),
  )

  let compatibleClipboardElements = validatedClipboardElements.filter((node) => {
    if (node.type === CUSTOM_NOTE_NODE) return true

    const nodeDefaultValue = getNodeDefaultValueForPaste(node, nodesMetaDataMap)
    if (!nodeDefaultValue) return false

    if (
      shouldRunCompatibilityCheck &&
      !isClipboardValueCompatibleWithDefault(nodeDefaultValue, node.data)
    ) {
      return false
    }

    return true
  })

  if (shouldRunCompatibilityCheck) {
    compatibleClipboardElements = pruneClipboardNodesWithFilteredAncestors(
      validatedClipboardElements,
      compatibleClipboardElements,
    )
  }

  const compatibleClipboardNodeIds = new Set(compatibleClipboardElements.map((node) => node.id))
  const filteredNodeCount = shouldRunCompatibilityCheck
    ? validatedClipboardElements.length - compatibleClipboardElements.length
    : 0
  const filteredEdgeCount = shouldRunCompatibilityCheck
    ? validatedClipboardEdges.filter(
        (edge) =>
          !compatibleClipboardNodeIds.has(edge.source) ||
          !compatibleClipboardNodeIds.has(edge.target),
      ).length
    : 0
  const hasCompatibilityWarning =
    shouldRunCompatibilityCheck && (filteredNodeCount > 0 || filteredEdgeCount > 0)

  if (!compatibleClipboardElements.length) {
    return { status: 'empty', hasCompatibilityWarning }
  }

  const rootClipboardNodes = compatibleClipboardElements.filter(
    (node) => !node.parentId || !compatibleClipboardNodeIds.has(node.parentId),
  )
  const positionReferenceNodes = rootClipboardNodes.length
    ? rootClipboardNodes
    : compatibleClipboardElements
  const { x, y } = getTopLeftNodePosition(positionReferenceNodes)
  const offsetX = targetPosition.x - x
  const offsetY = targetPosition.y - y

  const nodesToPaste: Node[] = []
  const edgesToPaste: Edge[] = []
  let idMapping: Record<string, string> = {}
  const pastedNodesMap: Record<string, Node> = {}
  const parentChildrenToAppend: { parentId: string; childId: string; childType: BlockEnum }[] = []
  const selectedNodes = nodes.filter((node) => node.selected)
  // Same-canvas copy keeps the source container selected, so only treat a
  // selected container as the paste target when it is not part of the clipboard.
  const selectedContainerNode =
    selectedNodes.length === 1 &&
    (selectedNodes[0]?.data.type === BlockEnum.Iteration ||
      selectedNodes[0]?.data.type === BlockEnum.Loop) &&
    !compatibleClipboardNodeIds.has(selectedNodes[0].id)
      ? selectedNodes[0]
      : undefined

  rootClipboardNodes.forEach((nodeToPaste, index) => {
    const nodeDefaultValue = getNodeDefaultValueForPaste(nodeToPaste, nodesMetaDataMap)
    if (nodeToPaste.type !== CUSTOM_NOTE_NODE && !nodeDefaultValue) return

    if (selectedContainerNode && COMMON_NESTED_DISALLOW_PASTE_NODES.includes(nodeToPaste.data.type))
      return

    const mergedData = mergePastedNodeData(
      nodeToPaste,
      nodeDefaultValue as Record<string, unknown> | undefined,
      shouldRunCompatibilityCheck,
    )
    const { sourceTitle, sourceDesc } = resolvePastedTitleAndDesc(mergedData, nodeToPaste)

    const { newNode, newIterationStartNode, newLoopStartNode } = generateNewNode({
      type: nodeToPaste.type,
      data: {
        ...mergedData,
        type: nodeToPaste.data.type,
        desc: sourceDesc,
        selected: false,
        _isBundled: false,
        _connectedSourceHandleIds: [],
        _connectedTargetHandleIds: [],
        _dimmed: false,
        isInIteration: false,
        iteration_id: undefined,
        isInLoop: false,
        loop_id: undefined,
        title: getUniquePastedNodeTitle(sourceTitle, reservedNodeTitles),
      },
      position: {
        x: nodeToPaste.position.x + offsetX,
        y: nodeToPaste.position.y + offsetY,
      },
      extent: nodeToPaste.extent,
      zIndex: 0,
    })
    newNode.id = newNode.id + index

    let newChildren: Node[] = []
    if (nodeToPaste.data.type === BlockEnum.Iteration) {
      if (newIterationStartNode) {
        newIterationStartNode.parentId = newNode.id
        const iterationNodeData = newNode.data as IterationNodeType
        iterationNodeData.start_node_id = newIterationStartNode.id
      }

      const oldIterationStartNodeInClipboard = compatibleClipboardElements.find(
        (n) => n.parentId === nodeToPaste.id && n.type === CUSTOM_ITERATION_START_NODE,
      )
      if (oldIterationStartNodeInClipboard && newIterationStartNode)
        idMapping[oldIterationStartNodeInClipboard.id] = newIterationStartNode.id

      const copiedIterationChildren = compatibleClipboardElements.filter(
        (n) => n.parentId === nodeToPaste.id && n.type !== CUSTOM_ITERATION_START_NODE,
      )
      if (copiedIterationChildren.length) {
        newChildren = createCopiedContainerChildren({
          copiedChildren: copiedIterationChildren,
          containerType: BlockEnum.Iteration,
          newContainerId: newNode.id,
          nodesMetaDataMap,
          shouldRunCompatibilityCheck,
          reservedNodeTitles,
          idMapping,
        })
      } else if (copyIterationChildren) {
        const oldIterationStartNode = nodes.find(
          (n) => n.parentId === nodeToPaste.id && n.type === CUSTOM_ITERATION_START_NODE,
        )
        if (oldIterationStartNode && newIterationStartNode)
          idMapping[oldIterationStartNode.id] = newIterationStartNode.id

        const { copyChildren, newIdMapping } = copyIterationChildren(
          nodeToPaste.id,
          newNode.id,
          idMapping,
        )
        newChildren = copyChildren
        idMapping = newIdMapping
      }

      newChildren.forEach((child) => {
        newNode.data._children?.push({
          nodeId: child.id,
          nodeType: child.data.type,
        })
      })
      if (newIterationStartNode) newChildren.push(newIterationStartNode)
    } else if (nodeToPaste.data.type === BlockEnum.Loop) {
      if (newLoopStartNode) {
        newLoopStartNode.parentId = newNode.id
        const loopNodeData = newNode.data as LoopNodeType
        loopNodeData.start_node_id = newLoopStartNode.id
      }

      const oldLoopStartNodeInClipboard = compatibleClipboardElements.find(
        (n) => n.parentId === nodeToPaste.id && n.type === CUSTOM_LOOP_START_NODE,
      )
      if (oldLoopStartNodeInClipboard && newLoopStartNode)
        idMapping[oldLoopStartNodeInClipboard.id] = newLoopStartNode.id

      const copiedLoopChildren = compatibleClipboardElements.filter(
        (n) => n.parentId === nodeToPaste.id && n.type !== CUSTOM_LOOP_START_NODE,
      )
      if (copiedLoopChildren.length) {
        newChildren = createCopiedContainerChildren({
          copiedChildren: copiedLoopChildren,
          containerType: BlockEnum.Loop,
          newContainerId: newNode.id,
          nodesMetaDataMap,
          shouldRunCompatibilityCheck,
          reservedNodeTitles,
          idMapping,
        })
      } else if (copyLoopChildren) {
        const oldLoopStartNode = nodes.find(
          (n) => n.parentId === nodeToPaste.id && n.type === CUSTOM_LOOP_START_NODE,
        )
        if (oldLoopStartNode && newLoopStartNode)
          idMapping[oldLoopStartNode.id] = newLoopStartNode.id

        const { copyChildren, newIdMapping } = copyLoopChildren(
          nodeToPaste.id,
          newNode.id,
          idMapping,
        )
        newChildren = copyChildren
        idMapping = newIdMapping
      }

      newChildren.forEach((child) => {
        newNode.data._children?.push({
          nodeId: child.id,
          nodeType: child.data.type,
        })
      })
      if (newLoopStartNode) newChildren.push(newLoopStartNode)
    } else if (selectedContainerNode) {
      const isIteration = selectedContainerNode.data.type === BlockEnum.Iteration

      newNode.data.isInIteration = isIteration
      newNode.data.iteration_id = isIteration ? selectedContainerNode.id : undefined
      newNode.data.isInLoop = !isIteration
      newNode.data.loop_id = !isIteration ? selectedContainerNode.id : undefined

      newNode.parentId = selectedContainerNode.id
      newNode.zIndex = NESTED_ELEMENT_Z_INDEX
      newNode.positionAbsolute = {
        x: newNode.position.x,
        y: newNode.position.y,
      }
      newNode.position = getNestedNodePosition(newNode, selectedContainerNode)
      parentChildrenToAppend.push({
        parentId: selectedContainerNode.id,
        childId: newNode.id,
        childType: newNode.data.type,
      })
    }

    idMapping[nodeToPaste.id] = newNode.id
    nodesToPaste.push(newNode)
    pastedNodesMap[newNode.id] = newNode

    if (newChildren.length) {
      newChildren.forEach((child) => {
        pastedNodesMap[child.id] = child
      })
      nodesToPaste.push(...newChildren)
    }
  })

  if (!nodesToPaste.length) {
    return { status: 'empty', hasCompatibilityWarning }
  }

  const resolveNodeId = (id: string) => idMapping[id]
  nodesToPaste.forEach((node, index) => {
    node.data = getTransferredToolData(node.data, resourceKind, resolveNodeId)
    preparePastedNodeData?.(node)
    const remappedNode = getNodeUsedVars(node).reduce((currentNode, selector) => {
      if (!Array.isArray(selector) || !selector.length) return currentNode
      const mappedNodeId = idMapping[selector[0]!]
      if (!mappedNodeId) return currentNode

      return updateNodeVars(currentNode, selector, [mappedNodeId, ...selector.slice(1)])
    }, node)
    nodesToPaste[index] = remappedNode
    pastedNodesMap[remappedNode.id] = remappedNode
  })

  validatedClipboardEdges.forEach((edge) => {
    const sourceId = idMapping[edge.source]
    const targetId = idMapping[edge.target]

    if (sourceId && targetId) {
      const sourceNode = pastedNodesMap[sourceId]
      const targetNode = pastedNodesMap[targetId]
      if (!sourceNode || !targetNode) return

      const parentNode =
        sourceNode.parentId && sourceNode.parentId === targetNode.parentId
          ? (pastedNodesMap[sourceNode.parentId] ?? nodes.find((n) => n.id === sourceNode.parentId))
          : null
      const isInIteration = parentNode?.data.type === BlockEnum.Iteration
      const isInLoop = parentNode?.data.type === BlockEnum.Loop
      const newEdge: Edge = {
        ...edge,
        id: `${sourceId}-${edge.sourceHandle}-${targetId}-${edge.targetHandle}`,
        source: sourceId,
        target: targetId,
        data: {
          ...edge.data,
          sourceType: sourceNode.data.type,
          targetType: targetNode.data.type,
          isInIteration,
          iteration_id: isInIteration ? parentNode?.id : undefined,
          isInLoop,
          loop_id: isInLoop ? parentNode?.id : undefined,
          _connectedNodeIsSelected: false,
        },
        zIndex: parentNode && (isInIteration || isInLoop) ? NESTED_ELEMENT_Z_INDEX : 0,
      }
      edgesToPaste.push(newEdge)
    }
  })

  if (!isChatflow) {
    nodesToPaste.forEach((node) => {
      if (
        NON_CHATFLOW_MEMORY_NODE_TYPES.includes(getNodeCatalogType(node.data)) &&
        'memory' in node.data
      )
        delete node.data.memory
    })
  }

  const nextNodes = produce(nodes, (draft: Node[]) => {
    parentChildrenToAppend.forEach(({ parentId, childId, childType }) => {
      const parent = draft.find((n) => n.id === parentId)
      if (parent) parent.data._children?.push({ nodeId: childId, nodeType: childType })
    })
    draft.push(...nodesToPaste)
  })

  const compatibleClipboardEdges = validatedClipboardEdges.filter(
    (edge) =>
      compatibleClipboardNodeIds.has(edge.source) && compatibleClipboardNodeIds.has(edge.target),
  )

  return {
    status: 'ready',
    nodes: nextNodes,
    edges: [...edges, ...edgesToPaste],
    pastedNodes: nodesToPaste,
    pastedEdges: edgesToPaste,
    acceptedClipboardData: {
      nodes: compatibleClipboardElements,
      edges: compatibleClipboardEdges,
    },
    hasCompatibilityWarning,
  }
}

export const parseWorkflowClipboardText = (
  text: string,
  currentClipboardVersion: string,
): WorkflowClipboardReadResult => {
  if (!text) return emptyClipboardReadResult

  try {
    const parsed = JSON.parse(text) as Partial<WorkflowClipboardPayload>
    if (
      parsed.kind !== WORKFLOW_CLIPBOARD_KIND ||
      typeof parsed.version !== 'string' ||
      !isNodeArray(parsed.nodes) ||
      !isEdgeArray(parsed.edges)
    ) {
      return emptyClipboardReadResult
    }

    const sourceVersion = parsed.version

    const validatedNodes = parsed.nodes.filter(isClipboardNodeStructurallyValid)
    const validatedEdges = parsed.edges.filter(isClipboardEdgeStructurallyValid)

    return {
      nodes: validatedNodes,
      edges: validatedEdges,
      sourceVersion,
      isVersionMismatch: sourceVersion !== currentClipboardVersion,
    }
  } catch {
    return emptyClipboardReadResult
  }
}

export const stringifyWorkflowClipboardData = (
  payload: WorkflowClipboardData,
  currentClipboardVersion: string,
): string => {
  const data: WorkflowClipboardPayload = {
    kind: WORKFLOW_CLIPBOARD_KIND,
    version: currentClipboardVersion,
    nodes: payload.nodes,
    edges: payload.edges,
  }

  return JSON.stringify(data)
}

// System clipboard transport
export const writeWorkflowClipboard = async (
  payload: WorkflowClipboardData,
  currentClipboardVersion: string,
): Promise<void> => {
  const text = stringifyWorkflowClipboardData(payload, currentClipboardVersion)
  await navigator.clipboard.writeText(text)
}

export const readWorkflowClipboard = async (
  currentClipboardVersion: string,
): Promise<WorkflowClipboardReadResult> => {
  try {
    const text = await navigator.clipboard.readText()
    return parseWorkflowClipboardText(text, currentClipboardVersion)
  } catch {
    return emptyClipboardReadResult
  }
}
