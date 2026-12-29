import type { WorkflowDataUpdater } from '../types'
import type { FetchWorkflowDraftResponse } from '@/types/workflow'
import { useCallback } from 'react'
import { useReactFlow } from 'reactflow'
import { useEventEmitterContextContext } from '@/context/event-emitter'
import { WORKFLOW_DATA_UPDATE } from '../constants'
import { initialEdges, initialNodes } from '../utils/workflow-init'

export const useWorkflowUpdate = () => {
  const reactflow = useReactFlow()
  const { eventEmitter } = useEventEmitterContextContext()

  const handleUpdateWorkflowCanvas = useCallback(
    // Without a viewport the canvas keeps its current pan and zoom.
    (
      payload: Omit<WorkflowDataUpdater, 'viewport'> & {
        viewport?: WorkflowDataUpdater['viewport']
        replacementId?: string | null
        features?: FetchWorkflowDraftResponse['features']
      },
    ) => {
      const { nodes, edges, viewport, replacementId, features } = payload

      eventEmitter?.emit({
        type: WORKFLOW_DATA_UPDATE,
        payload: {
          nodes: initialNodes(nodes, edges),
          edges: initialEdges(edges, nodes),
          ...(replacementId === undefined ? {} : { replacementId, viewport }),
          ...(features ? { features } : {}),
        },
      })

      if (
        viewport &&
        typeof viewport.x === 'number' &&
        typeof viewport.y === 'number' &&
        typeof viewport.zoom === 'number'
      )
        reactflow.setViewport(viewport)
    },
    [eventEmitter, reactflow],
  )

  return {
    handleUpdateWorkflowCanvas,
  }
}
