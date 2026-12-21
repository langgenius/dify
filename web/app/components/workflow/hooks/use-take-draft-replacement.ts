import type { Viewport } from 'reactflow'
import type { Edge, Node } from '../types'
import { useCallback } from 'react'
import { useFeaturesStore } from '@/app/components/base/features/hooks'
import { useWorkflowStore } from '../store/workflow'

type DraftGraph = { nodes: Node[]; edges: Edge[]; viewport?: Viewport }

/**
 * Records which import the graph on the canvas comes from. After an import, everything the page
 * remembers of the old graph goes with it: undo steps, and the backup that closes a preview.
 */
export const useTakeDraftReplacement = () => {
  const workflowStore = useWorkflowStore()
  const featuresStore = useFeaturesStore()

  return useCallback(
    (replacementId: string | null, { nodes, edges, viewport }: DraftGraph) => {
      const { draftReplacementId, backupDraft, environmentVariables, setWorkflowHistory } =
        workflowStore.getState()
      if (replacementId === draftReplacementId) return

      workflowStore.setState({
        draftReplacementId: replacementId,
        backupDraft: backupDraft && {
          nodes,
          edges,
          viewport: viewport ?? backupDraft.viewport,
          features: featuresStore?.getState().features ?? backupDraft.features,
          environmentVariables,
        },
      })

      const undoSteps = workflowStore.temporal.getState()
      undoSteps.pause()
      setWorkflowHistory({
        nodes,
        edges,
        workflowHistoryEvent: undefined,
        workflowHistoryEventMeta: undefined,
      })
      undoSteps.clear()
      undoSteps.resume()
    },
    [featuresStore, workflowStore],
  )
}
