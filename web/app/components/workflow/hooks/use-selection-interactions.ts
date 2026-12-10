import type { MouseEvent } from 'react'
import type { OnSelectionChangeFunc } from 'reactflow'
import type { Edge, Node } from '../types'
import { useCallback } from 'react'
import { useStoreApi } from 'reactflow'
import { useWorkflowStore } from '../store/workflow'
import { useCollaborativeWorkflow } from './use-collaborative-workflow'
import { useNodesReadOnly } from './use-workflow'

/** Sets `_isBundled` from `selectedIds`; returns `items` itself when nothing changes. */
const updateBundled = <T extends Node | Edge>(items: T[], selectedIds?: Set<string>): T[] => {
  let next: T[] | undefined
  items.forEach((item, index) => {
    if (!item.data) return
    const bundled = selectedIds?.has(item.id) ?? false
    if (Boolean(item.data._isBundled) === bundled) return
    next ??= items.slice()
    next[index] = { ...item, data: { ...item.data, _isBundled: bundled } }
  })
  return next ?? items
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
      const newNodes = updateBundled(nodes)
      if (newNodes !== nodes) collaborativeWorkflow.setNodes(newNodes, false)
      const newEdges = updateBundled(edges)
      if (newEdges !== edges) collaborativeWorkflow.setEdges(newEdges, false)
    }
  }, [collaborativeWorkflow, store])

  const handleSelectionChange = useCallback<OnSelectionChangeFunc>(
    ({ nodes: nodesInSelection, edges: edgesInSelection }) => {
      const { getNodes, edges, userSelectionRect } = store.getState()

      const nodes = getNodes()

      if (!userSelectionRect?.width || !userSelectionRect?.height) return

      const selectedNodeIds = new Set(nodesInSelection.map((n) => n.id))
      const newNodes = updateBundled(nodes, selectedNodeIds)
      if (newNodes !== nodes) collaborativeWorkflow.setNodes(newNodes, false)

      const selectedEdgeIds = new Set(edgesInSelection.map((e) => e.id))
      const newEdges = updateBundled(edges, selectedEdgeIds)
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
    const newNodes = updateBundled(nodes)
    if (newNodes !== nodes) collaborativeWorkflow.setNodes(newNodes, false)
    const newEdges = updateBundled(edges)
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
