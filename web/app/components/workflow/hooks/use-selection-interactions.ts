import type { MouseEvent } from 'react'
import type { OnSelectionChangeFunc } from 'reactflow'
import type { Edge, Node } from '../types'
import { useCallback } from 'react'
import { useStoreApi } from 'reactflow'
import { useWorkflowStore } from '../store/workflow'
import { useCollaborativeWorkflow } from './use-collaborative-workflow'
import { useNodesReadOnly } from './use-workflow'

const updateBundledNodes = (nodes: Node[], selectedNodeIds?: Set<string>): Node[] => {
  let changed = false
  for (let i = 0; i < nodes.length; i++) {
    const node = nodes[i]!
    const nextBundled = selectedNodeIds ? selectedNodeIds.has(node.id) : false
    if (Boolean(node.data._isBundled) !== nextBundled) {
      changed = true
      break
    }
  }
  if (!changed) return nodes

  return nodes.map((node) => {
    const nextBundled = selectedNodeIds ? selectedNodeIds.has(node.id) : false
    if (Boolean(node.data._isBundled) === nextBundled) return node
    return {
      ...node,
      data: {
        ...node.data,
        _isBundled: nextBundled,
      },
    }
  })
}

const updateBundledEdges = (edges: Edge[], selectedEdgeIds?: Set<string>): Edge[] => {
  let changed = false
  for (let i = 0; i < edges.length; i++) {
    const edge = edges[i]!
    if (!edge.data) continue
    const nextBundled = selectedEdgeIds ? selectedEdgeIds.has(edge.id) : false
    if (Boolean(edge.data._isBundled) !== nextBundled) {
      changed = true
      break
    }
  }
  if (!changed) return edges

  return edges.map((edge) => {
    if (!edge.data) return edge
    const nextBundled = selectedEdgeIds ? selectedEdgeIds.has(edge.id) : false
    if (Boolean(edge.data._isBundled) === nextBundled) return edge
    return {
      ...edge,
      data: {
        ...edge.data,
        _isBundled: nextBundled,
      },
    }
  })
}

export const useSelectionInteractions = () => {
  const store = useStoreApi()
  const workflowStore = useWorkflowStore()
  const collaborativeWorkflow = useCollaborativeWorkflow()
  const { getNodesReadOnly } = useNodesReadOnly()

  const handleSelectionStart = useCallback(() => {
    const { getNodes, edges, userSelectionRect } = store.getState()

    if (!userSelectionRect?.width || !userSelectionRect?.height) {
      const nodes = getNodes()
      const newNodes = updateBundledNodes(nodes)
      if (newNodes !== nodes) collaborativeWorkflow.setNodes(newNodes, false)
      const newEdges = updateBundledEdges(edges)
      if (newEdges !== edges) collaborativeWorkflow.setEdges(newEdges, false)
    }
  }, [collaborativeWorkflow, store])

  const handleSelectionChange = useCallback<OnSelectionChangeFunc>(
    ({ nodes: nodesInSelection, edges: edgesInSelection }) => {
      const { getNodes, edges, userSelectionRect } = store.getState()

      const nodes = getNodes()

      if (!userSelectionRect?.width || !userSelectionRect?.height) return

      const selectedNodeIds = new Set(nodesInSelection.map((n) => n.id))
      const newNodes = updateBundledNodes(nodes, selectedNodeIds)
      if (newNodes !== nodes) collaborativeWorkflow.setNodes(newNodes, false)

      const selectedEdgeIds = new Set(edgesInSelection.map((e) => e.id))
      const newEdges = updateBundledEdges(edges, selectedEdgeIds)
      if (newEdges !== edges) collaborativeWorkflow.setEdges(newEdges, false)
    },
    [collaborativeWorkflow, store],
  )

  const handleSelectionDrag = useCallback(
    (_: MouseEvent, nodesWithDrag: Node[]) => {
      workflowStore.setState({
        nodeAnimation: false,
      })

      if (getNodesReadOnly()) return

      const { nodes, setNodes } = collaborativeWorkflow.getState()
      const dragPositionById = new Map(nodesWithDrag.map((n) => [n.id, n.position]))
      let changed = false
      const newNodes = nodes.map((node) => {
        const nextPos = dragPositionById.get(node.id)
        if (!nextPos || (nextPos.x === node.position.x && nextPos.y === node.position.y))
          return node
        changed = true
        return {
          ...node,
          position: nextPos,
        }
      })
      if (changed) setNodes(newNodes, true, 'use-selection-interactions:handleSelectionDrag')
    },
    [collaborativeWorkflow, getNodesReadOnly, workflowStore],
  )

  const handleSelectionCancel = useCallback(() => {
    const { getNodes, edges } = store.getState()

    store.setState({
      userSelectionRect: null,
      userSelectionActive: false,
    })

    const nodes = getNodes()
    const newNodes = updateBundledNodes(nodes)
    if (newNodes !== nodes) collaborativeWorkflow.setNodes(newNodes, false)
    const newEdges = updateBundledEdges(edges)
    if (newEdges !== edges) collaborativeWorkflow.setEdges(newEdges, false)
  }, [collaborativeWorkflow, store])

  const handleSelectionContextMenu = useCallback(
    (e: MouseEvent) => {
      const target = e.target as HTMLElement
      if (!target.classList.contains('react-flow__nodesselection-rect')) return

      e.preventDefault()
      workflowStore.setState({
        contextMenuTarget: { type: 'selection' },
      })
    },
    [workflowStore],
  )

  return {
    handleSelectionStart,
    handleSelectionChange,
    handleSelectionDrag,
    handleSelectionCancel,
    handleSelectionContextMenu,
  }
}
