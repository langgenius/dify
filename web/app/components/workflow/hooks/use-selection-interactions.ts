import type { MouseEvent } from 'react'
import type { OnSelectionChangeFunc } from 'reactflow'
import type { Node } from '../types'
import { produce } from 'immer'
import { useCallback } from 'react'
import { useStoreApi } from 'reactflow'
import { useWorkflowStore } from '../store/workflow'
import { useCollaborativeWorkflow } from './use-collaborative-workflow'
import { useNodesReadOnly } from './use-workflow'

export const useSelectionInteractions = () => {
  const store = useStoreApi()
  const workflowStore = useWorkflowStore()
  const collaborativeWorkflow = useCollaborativeWorkflow()
  const { getNodesReadOnly } = useNodesReadOnly()

  const handleSelectionStart = useCallback(() => {
    const { getNodes, edges, userSelectionRect } = store.getState()

    if (!userSelectionRect?.width || !userSelectionRect?.height) {
      const nodes = getNodes()
      const newNodes = produce(nodes, (draft) => {
        draft.forEach((node) => {
          if (node.data._isBundled) node.data._isBundled = false
        })
      })
      collaborativeWorkflow.setNodes(newNodes, false)
      const newEdges = produce(edges, (draft) => {
        draft.forEach((edge) => {
          if (edge.data._isBundled) edge.data._isBundled = false
        })
      })
      collaborativeWorkflow.setEdges(newEdges, false)
    }
  }, [collaborativeWorkflow, store])

  const handleSelectionChange = useCallback<OnSelectionChangeFunc>(
    ({ nodes: nodesInSelection, edges: edgesInSelection }) => {
      const { getNodes, edges, userSelectionRect } = store.getState()

      const nodes = getNodes()

      if (!userSelectionRect?.width || !userSelectionRect?.height) return

      const newNodes = produce(nodes, (draft) => {
        draft.forEach((node) => {
          const nodeInSelection = nodesInSelection.find((n) => n.id === node.id)

          if (nodeInSelection) node.data._isBundled = true
          else node.data._isBundled = false
        })
      })
      collaborativeWorkflow.setNodes(newNodes, false)
      const newEdges = produce(edges, (draft) => {
        draft.forEach((edge) => {
          const edgeInSelection = edgesInSelection.find((e) => e.id === edge.id)

          if (edgeInSelection) edge.data._isBundled = true
          else edge.data._isBundled = false
        })
      })
      collaborativeWorkflow.setEdges(newEdges, false)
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
      const newNodes = produce(nodes, (draft) => {
        draft.forEach((node) => {
          const dragNode = nodesWithDrag.find((n) => n.id === node.id)

          if (dragNode) node.position = dragNode.position
        })
      })
      setNodes(newNodes, true, 'use-selection-interactions:handleSelectionDrag')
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
    const newNodes = produce(nodes, (draft) => {
      draft.forEach((node) => {
        if (node.data._isBundled) node.data._isBundled = false
      })
    })
    collaborativeWorkflow.setNodes(newNodes, false)
    const newEdges = produce(edges, (draft) => {
      draft.forEach((edge) => {
        if (edge.data._isBundled) edge.data._isBundled = false
      })
    })
    collaborativeWorkflow.setEdges(newEdges, false)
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
