import type { WorkflowGenerateResponse } from '@dify/contracts/api/console/workflow-generate/types.gen'
import { useStorageValue } from '@/utils/storage'
import { generatedWorkflowHistoryStorage } from './storage'

// Upper bound on retained generations. Each version embeds a full graph
// (tens of KB for a large refine), and sessionStorage offers ~5MB for the
// whole origin — an unbounded history can hit the quota mid-session and
// silently stop persisting. Ten comfortably covers "compare a few attempts".
const MAX_VERSIONS = 10

type Params = {
  storageKey: string
}

/**
 * Session-storage-backed version history for generated workflows.
 *
 * Mirrors ``app/configuration/config/automatic/use-gen-data.ts`` so the
 * cmd+k workflow generator's UX (left pane edit → Generate → right pane
 * version selector) matches the existing Prompt Generator.
 */
const useGenGraph = ({ storageKey }: Params) => {
  const historyItem = generatedWorkflowHistoryStorage(storageKey)
  const { versions, index } = useStorageValue(historyItem)

  const currentVersionIndex = Math.min(index, Math.max(versions.length - 1, 0))

  const addVersion = (version: WorkflowGenerateResponse) => {
    historyItem.set((current) => {
      const nextVersions = [...current.versions, version].slice(-MAX_VERSIONS)
      return { versions: nextVersions, index: nextVersions.length - 1 }
    })
  }

  const setCurrentVersionIndex = (next: number | ((current: number) => number)) => {
    historyItem.set((current) => ({
      ...current,
      index: typeof next === 'function' ? next(current.index) : next,
    }))
  }

  return {
    versions,
    addVersion,
    currentVersionIndex,
    setCurrentVersionIndex,
    current: versions[currentVersionIndex],
  }
}

export default useGenGraph
