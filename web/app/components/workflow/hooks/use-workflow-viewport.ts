import { useCallback } from 'react'
import { useStoreApi } from 'reactflow'
import { useHooksStore } from '../hooks-store/store'
import { useStore } from '../store/workflow'

export const useWorkflowViewport = () => {
  const canvas = useStoreApi()
  const viewportInteractiveWhileReadOnly = useStore(
    (state) => state.viewportInteractiveWhileReadOnly,
  )
  const onViewportInteraction = useHooksStore((state) => state.onViewportInteraction)

  const handleViewportUserInteraction = useCallback(() => {
    onViewportInteraction()
    canvas.getState().d3Selection?.interrupt()
  }, [canvas, onViewportInteraction])

  return { viewportInteractiveWhileReadOnly, handleViewportUserInteraction }
}
