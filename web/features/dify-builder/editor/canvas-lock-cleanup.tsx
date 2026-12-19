import { useEffect } from 'react'
import { useWorkflowAppSelector as useStore } from '@/app/components/workflow-app/store/workflow'

export const DifyBuilderCanvasLockCleanup = ({ enabled }: { enabled: boolean }) => {
  const setCanvasReadOnly = useStore((state) => state.setCanvasReadOnly)
  const setWorkflowDraftSyncPhase = useStore((state) => state.setWorkflowDraftSyncPhase)

  // Release after the parent's session cleanup, which can still update the lock.
  useEffect(() => {
    const release = () => {
      setWorkflowDraftSyncPhase?.('idle')
      setCanvasReadOnly(false)
    }
    if (!enabled) {
      release()
      return
    }
    return release
  }, [enabled, setCanvasReadOnly, setWorkflowDraftSyncPhase])

  return null
}
