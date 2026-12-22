import type { SchematicEdge } from './types'

export type HighlightedPath = {
  nodeIds: Set<string>
  edgeIds: Set<string>
}

export type NodeNeighborSummary = {
  upstreamCount: number
  downstreamCount: number
}

/**
 * Computes all upstream ancestors and downstream descendants reachable from a focus node,
 * plus the edges along those causal chains.
 */
export function computeConnectedPath(focusNodeId: string, edges: SchematicEdge[]): HighlightedPath {
  const incoming = new Map<string, SchematicEdge[]>()
  const outgoing = new Map<string, SchematicEdge[]>()

  for (const edge of edges) {
    const out = outgoing.get(edge.source) ?? []
    out.push(edge)
    outgoing.set(edge.source, out)

    const inc = incoming.get(edge.target) ?? []
    inc.push(edge)
    incoming.set(edge.target, inc)
  }

  const nodeIds = new Set<string>([focusNodeId])
  const edgeIds = new Set<string>()

  // Traverse upstream
  const upQueue = [focusNodeId]
  const upVisited = new Set<string>([focusNodeId])
  while (upQueue.length > 0) {
    const curr = upQueue.shift()!
    for (const edge of incoming.get(curr) ?? []) {
      edgeIds.add(edge.id)
      nodeIds.add(edge.source)
      if (!upVisited.has(edge.source)) {
        upVisited.add(edge.source)
        upQueue.push(edge.source)
      }
    }
  }

  // Traverse downstream
  const downQueue = [focusNodeId]
  const downVisited = new Set<string>([focusNodeId])
  while (downQueue.length > 0) {
    const curr = downQueue.shift()!
    for (const edge of outgoing.get(curr) ?? []) {
      edgeIds.add(edge.id)
      nodeIds.add(edge.target)
      if (!downVisited.has(edge.target)) {
        downVisited.add(edge.target)
        downQueue.push(edge.target)
      }
    }
  }

  return { nodeIds, edgeIds }
}

export function computeNodeNeighborSummary(
  nodeId: string,
  edges: SchematicEdge[],
): NodeNeighborSummary {
  const upstream = new Set<string>()
  const downstream = new Set<string>()

  for (const edge of edges) {
    if (edge.target === nodeId) upstream.add(edge.source)
    if (edge.source === nodeId) downstream.add(edge.target)
  }

  return {
    upstreamCount: upstream.size,
    downstreamCount: downstream.size,
  }
}
