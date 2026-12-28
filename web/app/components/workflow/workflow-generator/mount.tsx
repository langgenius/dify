import { lazy, Suspense } from 'react'
import { useWorkflowGeneratorStore } from './store'

// Lazy-load the modal so the bundle of the common layout stays light;
// the modal is only mounted on demand when cmd+k `/create` fires.
const WorkflowGeneratorModal = lazy(() => import('./index'))

/**
 * Global mount point for the workflow generator modal. Place once in the
 * common layout next to ``<GotoAnything />`` — the modal opens whenever the
 * zustand store flips ``isOpen`` to true.
 */
const WorkflowGeneratorMount = () => {
  const isOpen = useWorkflowGeneratorStore((s) => s.isOpen)
  if (!isOpen) return null
  return (
    <Suspense fallback={null}>
      <WorkflowGeneratorModal />
    </Suspense>
  )
}

export default WorkflowGeneratorMount
