import type { SyncDraftCallback } from '@/app/components/workflow/hooks-store/store'
import { produce } from 'immer'
import { useCollaborativeWorkflow } from './use-collaborative-workflow'
import { useNodesSyncDraft } from './use-nodes-sync-draft'
import { useNodesReadOnly } from './use-workflow'

type NodeDataUpdatePayload = {
  id: string
  data: Record<string, unknown>
}

export const useNodeDataUpdate = () => {
  const { handleSyncWorkflowDraft } = useNodesSyncDraft()
  const { getNodesReadOnly } = useNodesReadOnly()
  const collaborativeWorkflow = useCollaborativeWorkflow()

  const handleNodeDataUpdate = ({ id, data }: NodeDataUpdatePayload) => {
    const { nodes, setNodes } = collaborativeWorkflow.getState()
    const newNodes = produce(nodes, (draft) => {
      const currentNode = draft.find((node) => node.id === id)!

      if (currentNode) currentNode.data = { ...currentNode.data, ...data }
    })
    setNodes(newNodes)
  }

  const handleNodeDataUpdateWithSyncDraft = (
    payload: NodeDataUpdatePayload,
    options?: {
      sync?: boolean
      notRefreshWhenSyncError?: boolean
      callback?: SyncDraftCallback
    },
  ) => {
    if (getNodesReadOnly()) return

    handleNodeDataUpdate(payload)
    void handleSyncWorkflowDraft(options?.sync, options?.notRefreshWhenSyncError, options?.callback)
  }

  return {
    handleNodeDataUpdate,
    handleNodeDataUpdateWithSyncDraft,
  }
}
