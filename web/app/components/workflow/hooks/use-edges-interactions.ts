import type { EdgeMouseHandler, OnEdgesChange } from 'reactflow'
import { produce } from 'immer'
import { useStoreApi } from 'reactflow'
import { useWorkflowStore } from '../store/workflow'
import { useCollaborativeWorkflow } from './use-collaborative-workflow'
import {
  applyConnectedHandleNodeData,
  buildContextMenuEdges,
  clearEdgeMenuIfNeeded,
  clearNodeSelectionState,
  updateEdgeHoverState,
  updateEdgeSelectionState,
} from './use-edges-interactions.helpers'
import { useNodesSyncDraft } from './use-nodes-sync-draft'
import { useNodesReadOnly } from './use-workflow'
import { useWorkflowHistory, WorkflowHistoryEvent } from './use-workflow-history'

export const useEdgesInteractions = () => {
  const store = useStoreApi()
  const { handleSyncWorkflowDraft } = useNodesSyncDraft()
  const { getNodesReadOnly } = useNodesReadOnly()
  const { saveStateToHistory } = useWorkflowHistory()
  const workflowStore = useWorkflowStore()
  const collaborativeWorkflow = useCollaborativeWorkflow()

  const deleteEdgeById = (edgeId: string) => {
    const { nodes, setNodes, edges, setEdges } = collaborativeWorkflow.getState()
    const currentEdgeIndex = edges.findIndex((edge) => edge.id === edgeId)

    if (currentEdgeIndex < 0) return
    const currentEdge = edges[currentEdgeIndex]!
    const newNodes = applyConnectedHandleNodeData(nodes, [{ type: 'remove', edge: currentEdge }])
    setNodes(newNodes)
    const newEdges = produce(edges, (draft) => {
      draft.splice(currentEdgeIndex, 1)
    })
    setEdges(newEdges)
    if (
      clearEdgeMenuIfNeeded({
        contextMenuTarget: workflowStore.getState().contextMenuTarget,
        edgeIds: [currentEdge.id],
      })
    )
      workflowStore.setState({ contextMenuTarget: undefined })
    handleSyncWorkflowDraft()
    saveStateToHistory(WorkflowHistoryEvent.EdgeDelete)
  }

  const handleEdgeEnter: EdgeMouseHandler = (_, edge) => {
    if (getNodesReadOnly()) return

    const { edges } = store.getState()
    collaborativeWorkflow.setEdges(updateEdgeHoverState(edges, edge.id, true), false)
  }

  const handleEdgeLeave: EdgeMouseHandler = (_, edge) => {
    if (getNodesReadOnly()) return

    const { edges } = store.getState()
    collaborativeWorkflow.setEdges(updateEdgeHoverState(edges, edge.id, false), false)
  }

  // The caller owns draft synchronization and history for the complete user action.
  const removeBranchEdges = (nodeId: string, branchIds: string[]) => {
    if (getNodesReadOnly()) return false

    const { nodes, setNodes, edges, setEdges } = collaborativeWorkflow.getState()
    const edgeWillBeDeleted = edges.filter(
      (edge) =>
        edge.source === nodeId &&
        edge.sourceHandle != null &&
        branchIds.includes(edge.sourceHandle),
    )

    if (!edgeWillBeDeleted.length) return false

    const newNodes = applyConnectedHandleNodeData(
      nodes,
      edgeWillBeDeleted.map((edge) => ({ type: 'remove' as const, edge })),
    )
    setNodes(newNodes)
    const newEdges = produce(edges, (draft) => {
      return draft.filter((edge) => !edgeWillBeDeleted.find((e) => e.id === edge.id))
    })
    setEdges(newEdges)
    if (
      clearEdgeMenuIfNeeded({
        contextMenuTarget: workflowStore.getState().contextMenuTarget,
        edgeIds: edgeWillBeDeleted.map((edge) => edge.id),
      })
    ) {
      workflowStore.setState({ contextMenuTarget: undefined })
    }
    return true
  }

  const handleEdgeDeleteByDeleteBranch = (nodeId: string, branchId: string) => {
    if (!removeBranchEdges(nodeId, [branchId])) return

    handleSyncWorkflowDraft()
    saveStateToHistory(WorkflowHistoryEvent.EdgeDeleteByDeleteBranch)
  }

  const handleEdgeDelete = () => {
    if (getNodesReadOnly()) return
    const { edges } = collaborativeWorkflow.getState()
    const currentEdge = edges.find((edge) => edge.selected)

    if (!currentEdge) return

    deleteEdgeById(currentEdge.id)
  }

  const handleEdgeDeleteById = (edgeId: string) => {
    if (getNodesReadOnly()) return

    deleteEdgeById(edgeId)
  }

  const handleEdgesChange: OnEdgesChange = (changes) => {
    if (getNodesReadOnly()) return

    const { edges, setEdges } = collaborativeWorkflow.getState()
    setEdges(updateEdgeSelectionState(edges, changes))
  }

  const handleEdgeSourceHandleChange = (
    nodeId: string,
    oldHandleId: string,
    newHandleId: string,
  ) => {
    if (getNodesReadOnly()) return

    const { nodes, setNodes, edges, setEdges } = collaborativeWorkflow.getState()

    // Find edges connected to the old handle
    const affectedEdges = edges.filter(
      (edge) => edge.source === nodeId && edge.sourceHandle === oldHandleId,
    )

    if (affectedEdges.length === 0) return

    // Update node metadata: remove old handle, add new handle
    const newNodes = applyConnectedHandleNodeData(nodes, [
      ...affectedEdges.map((edge) => ({ type: 'remove' as const, edge })),
      ...affectedEdges.map((edge) => ({
        type: 'add' as const,
        edge: { ...edge, sourceHandle: newHandleId },
      })),
    ])
    setNodes(newNodes)

    // Update edges to use new sourceHandle and regenerate edge IDs
    const newEdges = produce(edges, (draft) => {
      draft.forEach((edge) => {
        if (edge.source === nodeId && edge.sourceHandle === oldHandleId) {
          edge.sourceHandle = newHandleId
          edge.id = `${edge.source}-${newHandleId}-${edge.target}-${edge.targetHandle}`
        }
      })
    })
    setEdges(newEdges)
    if (
      clearEdgeMenuIfNeeded({
        contextMenuTarget: workflowStore.getState().contextMenuTarget,
        edgeIds: affectedEdges.map((edge) => edge.id),
      })
    ) {
      workflowStore.setState({ contextMenuTarget: undefined })
    }
    handleSyncWorkflowDraft()
    saveStateToHistory(WorkflowHistoryEvent.EdgeSourceHandleChange)
  }

  const handleEdgeContextMenu: EdgeMouseHandler = (e, edge) => {
    if (getNodesReadOnly()) {
      e.stopPropagation()
      return
    }

    e.preventDefault()

    const { nodes, setNodes, edges, setEdges } = collaborativeWorkflow.getState()
    setEdges(buildContextMenuEdges(edges, edge.id))
    if (nodes.some((node) => node.data.selected || node.selected || node.data._isBundled)) {
      setNodes(clearNodeSelectionState(nodes))
    }

    workflowStore.setState({
      contextMenuTarget: {
        type: 'edge',
        edgeId: edge.id,
      },
    })
  }

  return {
    handleEdgeEnter,
    handleEdgeLeave,
    removeBranchEdges,
    handleEdgeDeleteByDeleteBranch,
    handleEdgeDelete,
    handleEdgeDeleteById,
    handleEdgesChange,
    handleEdgeSourceHandleChange,
    handleEdgeContextMenu,
  }
}
