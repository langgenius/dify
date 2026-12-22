import type {
  SchematicDirection,
  SchematicEdge,
  SchematicGridMetrics,
  SchematicLayoutResult,
  SchematicNode,
  SchematicPositionedNode,
  SchematicScopeGraph,
} from './types'
import { BlockEnum } from '../types'
import { routeSchematicEdges } from './orthogonal-router'

const ENTRY_BLOCK_TYPES = new Set<BlockEnum>([
  BlockEnum.Start,
  BlockEnum.StartPlaceholder,
  BlockEnum.TriggerSchedule,
  BlockEnum.TriggerWebhook,
  BlockEnum.TriggerPlugin,
  BlockEnum.IterationStart,
  BlockEnum.LoopStart,
  BlockEnum.DataSource,
  BlockEnum.DataSourceEmpty,
])

const GEOMETRY_BY_DIRECTION: Record<
  SchematicDirection,
  {
    nodeWidth: number
    nodeHeight: number
    colGap: number
    rowGap: number
    paddingX: number
    paddingY: number
  }
> = {
  LR: {
    nodeWidth: 184,
    nodeHeight: 64,
    colGap: 164,
    rowGap: 56,
    paddingX: 56,
    paddingY: 56,
  },
  TB: {
    nodeWidth: 184,
    nodeHeight: 64,
    colGap: 72,
    rowGap: 112,
    paddingX: 56,
    paddingY: 56,
  },
}

export const SCHEMATIC_NODE_WIDTH = 184
export const SCHEMATIC_NODE_HEIGHT = 64

function isEntryNode(node: SchematicNode): boolean {
  return ENTRY_BLOCK_TYPES.has(node.type)
}

function compareNodesStable(a: SchematicNode, b: SchematicNode): number {
  const entryDiff = Number(isEntryNode(b)) - Number(isEntryNode(a))
  if (entryDiff !== 0) return entryDiff
  const yDiff = a.originalPosition.y - b.originalPosition.y
  if (Math.abs(yDiff) > 1) return yDiff
  const xDiff = a.originalPosition.x - b.originalPosition.x
  if (Math.abs(xDiff) > 1) return xDiff
  return a.id.localeCompare(b.id)
}

function detectBackEdges(nodes: SchematicNode[], edges: SchematicEdge[]): Set<string> {
  const outgoing = new Map<string, SchematicEdge[]>()
  for (const node of nodes) outgoing.set(node.id, [])
  for (const edge of edges) {
    outgoing.get(edge.source)?.push(edge)
  }

  for (const list of outgoing.values()) {
    list.sort((a, b) => (a.branch?.order ?? 0) - (b.branch?.order ?? 0) || a.id.localeCompare(b.id))
  }

  const orderedNodes = [...nodes].sort(compareNodesStable)
  const visiting = new Set<string>()
  const visited = new Set<string>()
  const backEdgeIds = new Set<string>()

  const dfs = (nodeId: string) => {
    visiting.add(nodeId)
    for (const edge of outgoing.get(nodeId) ?? []) {
      if (edge.source === edge.target || visiting.has(edge.target)) {
        backEdgeIds.add(edge.id)
      } else if (!visited.has(edge.target)) {
        dfs(edge.target)
      }
    }
    visiting.delete(nodeId)
    visited.add(nodeId)
  }

  for (const node of orderedNodes) {
    if (!visited.has(node.id)) dfs(node.id)
  }

  return backEdgeIds
}

function splitConnectedComponents(
  nodes: SchematicNode[],
  edges: SchematicEdge[],
): { connectedComponents: SchematicNode[][]; disconnectedNodes: SchematicNode[] } {
  const undirected = new Map<string, Set<string>>()
  const degree = new Map<string, number>()

  for (const node of nodes) {
    undirected.set(node.id, new Set())
    degree.set(node.id, 0)
  }

  for (const edge of edges) {
    if (edge.source === edge.target) continue
    undirected.get(edge.source)?.add(edge.target)
    undirected.get(edge.target)?.add(edge.source)
    degree.set(edge.source, (degree.get(edge.source) ?? 0) + 1)
    degree.set(edge.target, (degree.get(edge.target) ?? 0) + 1)
  }

  const nodeById = new Map(nodes.map((node) => [node.id, node]))
  const disconnectedNodes: SchematicNode[] = []
  const visited = new Set<string>()
  const connectedComponents: SchematicNode[][] = []

  const orderedNodes = [...nodes].sort(compareNodesStable)

  for (const node of orderedNodes) {
    if ((degree.get(node.id) ?? 0) === 0) {
      disconnectedNodes.push(node)
      visited.add(node.id)
      continue
    }
    if (visited.has(node.id)) continue

    const component: SchematicNode[] = []
    const queue = [node.id]
    visited.add(node.id)

    while (queue.length > 0) {
      const currentId = queue.shift()!
      const currentNode = nodeById.get(currentId)
      if (currentNode) component.push(currentNode)

      for (const neighborId of undirected.get(currentId) ?? []) {
        if (!visited.has(neighborId)) {
          visited.add(neighborId)
          queue.push(neighborId)
        }
      }
    }

    connectedComponents.push(component)
  }

  // Sort components: entry-bearing first, then larger components, then top-most on canvas
  connectedComponents.sort((compA, compB) => {
    const aHasEntry = compA.some(isEntryNode) ? 1 : 0
    const bHasEntry = compB.some(isEntryNode) ? 1 : 0
    if (aHasEntry !== bHasEntry) return bHasEntry - aHasEntry
    if (compA.length !== compB.length) return compB.length - compA.length
    const aMinY = Math.min(...compA.map((n) => n.originalPosition.y))
    const bMinY = Math.min(...compB.map((n) => n.originalPosition.y))
    return aMinY - bMinY
  })

  return { connectedComponents, disconnectedNodes }
}

type ComponentCell = {
  stage: number
  lane: number
}

function layoutConnectedComponent(
  componentNodes: SchematicNode[],
  componentDagEdges: SchematicEdge[],
): Map<string, ComponentCell> {
  const nodeById = new Map(componentNodes.map((n) => [n.id, n]))
  const incoming = new Map<string, SchematicEdge[]>()
  const outgoing = new Map<string, SchematicEdge[]>()
  const inDegree = new Map<string, number>()

  for (const node of componentNodes) {
    incoming.set(node.id, [])
    outgoing.set(node.id, [])
    inDegree.set(node.id, 0)
  }

  for (const edge of componentDagEdges) {
    incoming.get(edge.target)?.push(edge)
    outgoing.get(edge.source)?.push(edge)
    inDegree.set(edge.target, (inDegree.get(edge.target) ?? 0) + 1)
  }

  for (const list of outgoing.values()) {
    list.sort((a, b) => {
      const orderDiff = (a.branch?.order ?? 0) - (b.branch?.order ?? 0)
      if (orderDiff !== 0) return orderDiff
      const nodeA = nodeById.get(a.target)
      const nodeB = nodeById.get(b.target)
      if (nodeA && nodeB) return compareNodesStable(nodeA, nodeB)
      return a.target.localeCompare(b.target)
    })
  }

  // Step 1: Longest-path topological layering (Kahn's algorithm)
  const stageById = new Map<string, number>()
  const remainingIn = new Map(inDegree)
  const queue: string[] = [...componentNodes]
    .filter((node) => (remainingIn.get(node.id) ?? 0) === 0)
    .sort(compareNodesStable)
    .map((node) => node.id)

  for (const rootId of queue) stageById.set(rootId, 0)

  const topoOrder: string[] = []
  while (queue.length > 0) {
    const id = queue.shift()!
    topoOrder.push(id)
    const currentStage = stageById.get(id) ?? 0

    for (const edge of outgoing.get(id) ?? []) {
      const nextStage = Math.max(stageById.get(edge.target) ?? 0, currentStage + 1)
      stageById.set(edge.target, nextStage)
      const nextIn = (remainingIn.get(edge.target) ?? 1) - 1
      remainingIn.set(edge.target, nextIn)
      if (nextIn === 0) queue.push(edge.target)
    }
  }

  // Safety fallback for any unvisited nodes
  for (const node of componentNodes) {
    if (!stageById.has(node.id)) stageById.set(node.id, 0)
  }

  // Pull non-entry root nodes right next to their earliest child to avoid overly long leading lines
  for (const node of componentNodes) {
    if ((inDegree.get(node.id) ?? 0) === 0 && !isEntryNode(node)) {
      const children = outgoing.get(node.id) ?? []
      if (children.length > 0) {
        const minChildStage = Math.min(...children.map((e) => stageById.get(e.target) ?? 1))
        if (minChildStage > 1) stageById.set(node.id, minChildStage - 1)
      }
    }
  }

  const maxStage = Math.max(0, ...stageById.values())
  const stages: string[][] = Array.from({ length: maxStage + 1 }, () => [])
  for (const node of componentNodes) {
    const s = stageById.get(node.id) ?? 0
    stages[s]!.push(node.id)
  }

  // Step 2: Assign exact integer lanes preserving branch order and straight horizontal spines
  const laneById = new Map<string, number>()

  // Stage 0: place roots top-to-bottom in stable order
  stages[0]!.sort((a, b) => compareNodesStable(nodeById.get(a)!, nodeById.get(b)!))
  stages[0]!.forEach((id, index) => {
    laneById.set(id, index)
  })

  // Precompute sibling branch rank for each edge (0, 1, 2, ... among unique targets of same source)
  const edgeSiblingRank = new Map<string, number>()
  for (const edgesOfSource of outgoing.values()) {
    const seenTargets = new Set<string>()
    let rank = 0
    for (const edge of edgesOfSource) {
      if (!seenTargets.has(edge.target)) {
        seenTargets.add(edge.target)
        edgeSiblingRank.set(edge.id, rank)
        rank += 1
      } else {
        edgeSiblingRank.set(edge.id, Math.max(0, rank - 1))
      }
    }
  }

  for (let s = 1; s <= maxStage; s += 1) {
    const idsInStage = stages[s]!
    if (idsInStage.length === 0) continue

    const desiredById = new Map<
      string,
      { sortScore: number; targetLane: number; orderTie: number }
    >()

    for (const id of idsInStage) {
      const inEdges = incoming.get(id) ?? []
      if (inEdges.length === 0) {
        const node = nodeById.get(id)!
        desiredById.set(id, {
          sortScore: 1000 + node.originalPosition.y * 0.001,
          targetLane: 0,
          orderTie: 0,
        })
        continue
      }

      const parentScores: number[] = []
      let minBranchOrder = Number.POSITIVE_INFINITY

      for (const edge of inEdges) {
        const parentLane = laneById.get(edge.source) ?? 0
        const siblingRank = edgeSiblingRank.get(edge.id) ?? 0
        const branchOrder = edge.branch?.order ?? siblingRank
        minBranchOrder = Math.min(minBranchOrder, branchOrder)
        // Spread children from the same parent downward cleanly by their branch rank
        parentScores.push(parentLane + siblingRank)
      }

      parentScores.sort((a, b) => a - b)

      // Single parent: keep exact parentLane + siblingRank for straight spines & ordered fan-out.
      // Multi-parent merge: align with the median parent lane for balanced convergence.
      let targetLane: number
      let sortScore: number
      if (inEdges.length === 1) {
        targetLane = Math.round(parentScores[0]!)
        sortScore = parentScores[0]!
      } else {
        const rawParentLanes = inEdges.map((e) => laneById.get(e.source) ?? 0).sort((a, b) => a - b)
        const midIndex = Math.floor((rawParentLanes.length - 1) / 2)
        targetLane = rawParentLanes[midIndex]!
        sortScore = rawParentLanes.reduce((sum, v) => sum + v, 0) / rawParentLanes.length
      }

      desiredById.set(id, {
        sortScore,
        targetLane,
        orderTie: minBranchOrder,
      })
    }

    idsInStage.sort((a, b) => {
      const da = desiredById.get(a)!
      const db = desiredById.get(b)!
      if (Math.abs(da.sortScore - db.sortScore) > 0.001) return da.sortScore - db.sortScore
      if (da.orderTie !== db.orderTie) return da.orderTie - db.orderTie
      return compareNodesStable(nodeById.get(a)!, nodeById.get(b)!)
    })

    // Strict integer lane placement with zero overlap inside the stage column
    let nextAvailableLane = 0
    for (const id of idsInStage) {
      const desired = Math.max(0, desiredById.get(id)!.targetLane)
      const assigned = Math.max(desired, nextAvailableLane)
      laneById.set(id, assigned)
      nextAvailableLane = assigned + 1
    }
  }

  // Backward smoothing pass: if a single-child parent sits above/below its only child and the
  // target lane is free in its stage, align them to eliminate unnecessary zig-zags.
  for (let s = maxStage - 1; s >= 0; s -= 1) {
    const idsInStage = stages[s]!
    const occupied = new Set(idsInStage.map((id) => laneById.get(id) ?? 0))

    for (const id of idsInStage) {
      const outEdges = outgoing.get(id) ?? []
      const inEdges = incoming.get(id) ?? []
      if (outEdges.length === 1 && inEdges.length === 0) {
        const childLane = laneById.get(outEdges[0]!.target)
        const currentLane = laneById.get(id) ?? 0
        if (childLane !== undefined && childLane !== currentLane && !occupied.has(childLane)) {
          occupied.delete(currentLane)
          occupied.add(childLane)
          laneById.set(id, childLane)
        }
      }
    }
  }

  // Normalize minimum lane to 0
  const minLane = Math.min(...laneById.values())
  const result = new Map<string, ComponentCell>()
  for (const node of componentNodes) {
    result.set(node.id, {
      stage: stageById.get(node.id) ?? 0,
      lane: (laneById.get(node.id) ?? 0) - minLane,
    })
  }
  return result
}

export function computeSchematicLayout(
  graph: SchematicScopeGraph,
  direction: SchematicDirection = 'LR',
): SchematicLayoutResult {
  const geom = GEOMETRY_BY_DIRECTION[direction]
  const cellWidth = geom.nodeWidth + geom.colGap
  const cellHeight = geom.nodeHeight + geom.rowGap

  if (graph.nodes.length === 0) {
    const metrics: SchematicGridMetrics = {
      direction,
      nodeWidth: geom.nodeWidth,
      nodeHeight: geom.nodeHeight,
      colGap: geom.colGap,
      rowGap: geom.rowGap,
      cellWidth,
      cellHeight,
      paddingX: geom.paddingX,
      paddingY: geom.paddingY,
      cols: 0,
      rows: 0,
      canvasWidth: geom.paddingX * 2,
      canvasHeight: geom.paddingY * 2,
      disconnectedRowStart: null,
    }
    return { nodes: [], edges: [], metrics }
  }

  const backEdgeIds = detectBackEdges(graph.nodes, graph.edges)
  const annotatedEdges: SchematicEdge[] = graph.edges.map((edge) => ({
    ...edge,
    isBackEdge: backEdgeIds.has(edge.id),
  }))

  const { connectedComponents, disconnectedNodes } = splitConnectedComponents(
    graph.nodes,
    annotatedEdges,
  )

  const cellByNodeId = new Map<string, { col: number; row: number; isDisconnected: boolean }>()

  let currentLaneOffset = 0
  let maxStageUsed = 0

  for (const component of connectedComponents) {
    const componentIds = new Set(component.map((n) => n.id))
    const componentDagEdges = annotatedEdges.filter(
      (edge) => !edge.isBackEdge && componentIds.has(edge.source) && componentIds.has(edge.target),
    )

    const cells = layoutConnectedComponent(component, componentDagEdges)
    let componentMaxLane = 0

    for (const [id, cell] of cells) {
      maxStageUsed = Math.max(maxStageUsed, cell.stage)
      componentMaxLane = Math.max(componentMaxLane, cell.lane)
      const lane = currentLaneOffset + cell.lane
      const col = direction === 'LR' ? cell.stage : lane
      const row = direction === 'LR' ? lane : cell.stage
      cellByNodeId.set(id, { col, row, isDisconnected: false })
    }

    currentLaneOffset += componentMaxLane + 2
  }

  // Pack disconnected nodes neatly into a Windows-desktop-style grid strip
  let disconnectedRowStart: number | null = null
  if (disconnectedNodes.length > 0) {
    const orderedDisconnected = [...disconnectedNodes].sort(compareNodesStable)
    const connectedCols =
      cellByNodeId.size > 0
        ? Math.max(...Array.from(cellByNodeId.values()).map((c) => c.col)) + 1
        : 0
    const connectedRows =
      cellByNodeId.size > 0
        ? Math.max(...Array.from(cellByNodeId.values()).map((c) => c.row)) + 1
        : 0

    const stripCols = Math.max(
      4,
      Math.min(6, connectedCols || Math.ceil(Math.sqrt(orderedDisconnected.length))),
    )
    const startRow = connectedRows > 0 ? connectedRows + 1 : 0
    disconnectedRowStart = connectedRows > 0 ? startRow : null

    orderedDisconnected.forEach((node, idx) => {
      const col = idx % stripCols
      const row = startRow + Math.floor(idx / stripCols)
      cellByNodeId.set(node.id, { col, row, isDisconnected: true })
    })
  }

  const positionedNodes: SchematicPositionedNode[] = graph.nodes.map((node) => {
    const cell = cellByNodeId.get(node.id) ?? { col: 0, row: 0, isDisconnected: false }
    return {
      ...node,
      col: cell.col,
      row: cell.row,
      x: geom.paddingX + cell.col * cellWidth,
      y: geom.paddingY + cell.row * cellHeight,
      width: geom.nodeWidth,
      height: geom.nodeHeight,
      isDisconnected: cell.isDisconnected,
    }
  })

  const cols = Math.max(1, ...positionedNodes.map((n) => n.col + 1), maxStageUsed > 0 ? 1 : 1)
  const rows = Math.max(1, ...positionedNodes.map((n) => n.row + 1))

  const metrics: SchematicGridMetrics = {
    direction,
    nodeWidth: geom.nodeWidth,
    nodeHeight: geom.nodeHeight,
    colGap: geom.colGap,
    rowGap: geom.rowGap,
    cellWidth,
    cellHeight,
    paddingX: geom.paddingX,
    paddingY: geom.paddingY,
    cols,
    rows,
    canvasWidth: geom.paddingX * 2 + cols * geom.nodeWidth + Math.max(0, cols - 1) * geom.colGap,
    canvasHeight: geom.paddingY * 2 + rows * geom.nodeHeight + Math.max(0, rows - 1) * geom.rowGap,
    disconnectedRowStart,
  }

  const routedEdges = routeSchematicEdges(positionedNodes, annotatedEdges, metrics)

  return {
    nodes: positionedNodes,
    edges: routedEdges,
    metrics,
  }
}
