import type { Edge, Node } from '../types'
import type { SchematicCopy } from './copy'
import type {
  SchematicBreadcrumbItem,
  SchematicContainerSummary,
  SchematicEdge,
  SchematicNode,
  SchematicScopeGraph,
} from './types'
import { CUSTOM_NOTE_NODE } from '../note-node/constants'
import { BlockEnum } from '../types'
import { extractEdgeBranch } from './branch-labels'

const CONTAINER_BLOCK_TYPES = new Set<BlockEnum>([BlockEnum.Iteration, BlockEnum.Loop])
const CONTAINER_START_TYPES = new Set<BlockEnum>([BlockEnum.IterationStart, BlockEnum.LoopStart])

export function isContainerBlockType(type: BlockEnum | undefined): boolean {
  return !!type && CONTAINER_BLOCK_TYPES.has(type)
}

export function isNoteNode(node: Node): boolean {
  return node.type === CUSTOM_NOTE_NODE
}

export function isTransientNode(node: Node): boolean {
  return Boolean(node.data?._isTempNode || node.data?._isCandidate)
}

export function getNodeParentContainerId(node: Node): string | null {
  if (node.parentId) return node.parentId
  if (node.data?.isInIteration && node.data.iteration_id) return node.data.iteration_id
  if (node.data?.isInLoop && node.data.loop_id) return node.data.loop_id
  return null
}

function getNodeDisplayTitle(node: Node, resolveBlockTitle: (type: BlockEnum) => string): string {
  const customTitle = node.data?.title?.trim()
  if (customTitle) return customTitle
  return resolveBlockTitle(node.data.type)
}

function buildContainerSummary(
  containerId: string,
  allWorkflowNodes: Node[],
  allEdges: Edge[],
  resolveBlockTitle: (type: BlockEnum) => string,
): SchematicContainerSummary {
  const children = allWorkflowNodes.filter((node) => getNodeParentContainerId(node) === containerId)
  const childIdSet = new Set(children.map((node) => node.id))
  const meaningfulChildren = children.filter((node) => !CONTAINER_START_TYPES.has(node.data.type))
  const listSource = meaningfulChildren.length > 0 ? meaningfulChildren : children
  const internalEdgeCount = allEdges.filter(
    (edge) => childIdSet.has(edge.source) && childIdSet.has(edge.target),
  ).length

  return {
    childCount: meaningfulChildren.length,
    edgeCount: internalEdgeCount,
    previewItems: listSource.slice(0, 6).map((child) => ({
      id: child.id,
      title: getNodeDisplayTitle(child, resolveBlockTitle),
      type: child.data.type,
    })),
  }
}

export function projectWorkflowScope(
  rawNodes: Node[],
  rawEdges: Edge[],
  scopeId: string | null,
  copy: SchematicCopy,
  resolveBlockTitle: (type: BlockEnum) => string,
): SchematicScopeGraph {
  let hiddenNoteCount = 0
  const validNodes: Node[] = []

  for (const node of rawNodes) {
    if (isNoteNode(node)) {
      hiddenNoteCount += 1
      continue
    }
    if (isTransientNode(node) || !node.data?.type) continue
    validNodes.push(node)
  }

  const nodeById = new Map<string, Node>()
  const nodeTitleById = new Map<string, string>()
  for (const node of validNodes) {
    nodeById.set(node.id, node)
    nodeTitleById.set(node.id, getNodeDisplayTitle(node, resolveBlockTitle))
  }

  const scopeNodesRaw = validNodes.filter((node) => getNodeParentContainerId(node) === scopeId)
  const scopeNodeIds = new Set(scopeNodesRaw.map((node) => node.id))

  let containerCount = 0
  const nodes: SchematicNode[] = scopeNodesRaw.map((node) => {
    const isContainer = isContainerBlockType(node.data.type)
    if (isContainer) containerCount += 1

    return {
      id: node.id,
      title: nodeTitleById.get(node.id) ?? resolveBlockTitle(node.data.type),
      type: node.data.type,
      rawData: node.data,
      originalPosition: {
        x: node.position?.x ?? 0,
        y: node.position?.y ?? 0,
      },
      runningStatus: node.data._runningStatus,
      isContainer,
      containerSummary: isContainer
        ? buildContainerSummary(node.id, validNodes, rawEdges, resolveBlockTitle)
        : undefined,
      isSelectedOnCanvas: Boolean(node.selected || node.data.selected),
    }
  })

  const edges: SchematicEdge[] = rawEdges
    .filter(
      (edge) =>
        !edge.data?._isTemp && scopeNodeIds.has(edge.source) && scopeNodeIds.has(edge.target),
    )
    .map((edge) => {
      const sourceNode = nodeById.get(edge.source)
      return {
        id: edge.id,
        source: edge.source,
        target: edge.target,
        sourceHandle: edge.sourceHandle,
        targetHandle: edge.targetHandle,
        branch: extractEdgeBranch(edge, sourceNode, nodeTitleById, copy),
        sourceRunningStatus: edge.data?._sourceRunningStatus,
        targetRunningStatus: edge.data?._targetRunningStatus,
      }
    })

  const scopeNode = scopeId ? nodeById.get(scopeId) : undefined

  return {
    scopeId,
    scopeTitle: scopeNode ? (nodeTitleById.get(scopeNode.id) ?? null) : null,
    scopeType: scopeNode?.data.type ?? null,
    nodes,
    edges,
    hiddenNoteCount,
    containerCount,
  }
}

export function buildScopeBreadcrumbs(
  rawNodes: Node[],
  scopeId: string | null,
  copy: SchematicCopy,
  resolveBlockTitle: (type: BlockEnum) => string,
): SchematicBreadcrumbItem[] {
  const items: SchematicBreadcrumbItem[] = [{ id: null, title: copy.rootBreadcrumb }]
  if (!scopeId) return items

  const nodeById = new Map(rawNodes.map((node) => [node.id, node]))
  const chain: SchematicBreadcrumbItem[] = []
  const visited = new Set<string>()

  let currentId: string | null = scopeId
  while (currentId && !visited.has(currentId)) {
    visited.add(currentId)
    const node = nodeById.get(currentId)
    if (!node || !node.data?.type) break
    chain.push({
      id: node.id,
      title: getNodeDisplayTitle(node, resolveBlockTitle),
      type: node.data.type,
    })
    currentId = getNodeParentContainerId(node)
  }

  return [...items, ...chain.reverse()]
}
