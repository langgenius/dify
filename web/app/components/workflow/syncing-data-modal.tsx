import { useStore } from './store/workflow'

const SyncingDataModal = () => {
  const isSyncingWorkflowDraft = useStore((s) => s.isSyncingWorkflowDraft)

  if (!isSyncingWorkflowDraft) return null

  return <div className="absolute inset-0"></div>
}

export default SyncingDataModal
