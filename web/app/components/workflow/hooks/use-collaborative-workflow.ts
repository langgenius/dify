import type { Edge, Node } from '../types'
import { useCallback, useMemo } from 'react'
import { useStoreApi } from 'reactflow'
import { collaborationManager } from '../collaboration/core/collaboration-manager'

const sanitizeNodeForBroadcast = (node: Node): Node => {
  if (!node.data) return node

  if (!Object.prototype.hasOwnProperty.call(node.data, 'selected')) return node

  const sanitizedData = { ...node.data }
  delete (sanitizedData as Record<string, unknown>).selected

  return {
    ...node,
    data: sanitizedData,
  }
}

const sanitizeEdgeForBroadcast = (edge: Edge): Edge => {
  if (!edge.data) return edge

  if (!Object.prototype.hasOwnProperty.call(edge.data, '_connectedNodeIsSelected')) return edge

  const sanitizedData = { ...edge.data }
  delete (sanitizedData as Record<string, unknown>)._connectedNodeIsSelected

  return {
    ...edge,
    data: sanitizedData,
  }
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

        collabSetNodes(
          oldNodes.map(sanitizeNodeForBroadcast),
          newNodes.map(sanitizeNodeForBroadcast),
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

        collabSetEdges(edges.map(sanitizeEdgeForBroadcast), newEdges.map(sanitizeEdgeForBroadcast))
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
      applyGraphEdit(nodes: Node[], edges: Edge[]) {
        const accepted = collaborationManager.applyGraphEdit(
          state.getNodes().map(sanitizeNodeForBroadcast),
          nodes.map(sanitizeNodeForBroadcast),
          state.edges.map(sanitizeEdgeForBroadcast),
          edges.map(sanitizeEdgeForBroadcast),
        )
        if (!accepted) return false
        state.setNodes(nodes)
        state.setEdges(edges)
        return true
      },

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
