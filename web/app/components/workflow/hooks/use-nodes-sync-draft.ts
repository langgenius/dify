import type { SyncDraftCallback } from '../hooks-store/store'
import { useCallback } from 'react'
import { useHooksStore } from '@/app/components/workflow/hooks-store/store'
import { useStore } from '../store/workflow'
import { useNodesReadOnly } from './use-workflow'

export const useNodesSyncDraft = () => {
  const { getNodesReadOnly } = useNodesReadOnly()
  const debouncedSyncWorkflowDraft = useStore((s) => s.debouncedSyncWorkflowDraft)
  const doSyncWorkflowDraft = useHooksStore((s) => s.doSyncWorkflowDraft)
  const syncWorkflowDraftWhenPageClose = useHooksStore((s) => s.syncWorkflowDraftWhenPageClose)

  const handleSyncWorkflowDraft = useCallback(
    (sync?: boolean, notRefreshWhenSyncError?: boolean, callback?: SyncDraftCallback) => {
      if (getNodesReadOnly()) return

      if (sync) return doSyncWorkflowDraft(notRefreshWhenSyncError, callback)

      debouncedSyncWorkflowDraft(() => void doSyncWorkflowDraft())
    },
    [debouncedSyncWorkflowDraft, doSyncWorkflowDraft, getNodesReadOnly],
  )

  return {
    doSyncWorkflowDraft,
    handleSyncWorkflowDraft,
    syncWorkflowDraftWhenPageClose,
  }
}
