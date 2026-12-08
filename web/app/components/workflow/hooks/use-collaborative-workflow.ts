import type { Edge, Node } from '../types'
import { useCallback, useMemo } from 'react'
import { useStoreApi } from 'reactflow'
import { collaborationManager } from '../collaboration/core/collaboration-manager'

const sanitizeNodeForBroadcast = (node: Node, cache: Map<Node, Node>): Node => {
  if (!node.data) return node

  if (!Object.prototype.hasOwnProperty.call(node.data, 'selected')) return node

  const cached = cache.get(node)
  if (cached) return cached

  const sanitizedData = { ...node.data }
  delete (sanitizedData as Record<string, unknown>).selected

  const sanitized: Node = {
    ...node,
    data: sanitizedData,
  }
  cache.set(node, sanitized)
  return sanitized
}

const sanitizeEdgeForBroadcast = (edge: Edge, cache: Map<Edge, Edge>): Edge => {
  if (!edge.data) return edge

  if (!Object.prototype.hasOwnProperty.call(edge.data, '_connectedNodeIsSelected')) return edge

  const cached = cache.get(edge)
  if (cached) return cached

  const sanitizedData = { ...edge.data }
  delete (sanitizedData as Record<string, unknown>)._connectedNodeIsSelected

  const sanitized: Edge = {
    ...edge,
    data: sanitizedData,
  }
  cache.set(edge, sanitized)
  return sanitized
}

export const useCollaborativeWorkflow = () => {
  const store = useStoreApi()
  const { setNodes: collabSetNodes, setEdges: collabSetEdges } = collaborationManager

  const setNodes = useCallback(
    (
      newNodes: Node[],
      shouldBroadcast: boolean = true,
      source = 'use-collaborative-workflow:setNodes',
    ) => {
      const { getNodes, setNodes: reactFlowSetNodes } = store.getState()
      const oldNodes = getNodes()
      if (shouldBroadcast) {
        if (!collaborationManager.canApplyLocalGraphMutation()) return false

        const cache = new Map<Node, Node>()
        collabSetNodes(
          oldNodes.map((node) => sanitizeNodeForBroadcast(node, cache)),
          newNodes.map((node) => sanitizeNodeForBroadcast(node, cache)),
          source,
        )
      }
      reactFlowSetNodes(newNodes)
      return true
    },
    [store, collabSetNodes],
  )

  const setEdges = useCallback(
    (newEdges: Edge[], shouldBroadcast: boolean = true) => {
      const { edges, setEdges: reactFlowSetEdges } = store.getState()
      if (shouldBroadcast) {
        if (!collaborationManager.canApplyLocalGraphMutation()) return false

        const cache = new Map<Edge, Edge>()
        collabSetEdges(
          edges.map((edge) => sanitizeEdgeForBroadcast(edge, cache)),
          newEdges.map((edge) => sanitizeEdgeForBroadcast(edge, cache)),
        )
      }

      reactFlowSetEdges(newEdges)
      return true
    },
    [store, collabSetEdges],
  )

  const collaborativeStore = useCallback(() => {
    const state = store.getState()
    return {
      nodes: state.getNodes(),
      edges: state.edges,

      setNodes,
      setEdges,
    }
  }, [store, setNodes, setEdges])

  return useMemo(
    () => ({
      getState: collaborativeStore,
      setNodes,
      setEdges,
    }),
    [collaborativeStore, setEdges, setNodes],
  )
}
