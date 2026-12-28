import type { WorkflowGenerateResponse } from '@dify/contracts/api/console/workflow-generate/types.gen'
import { useStorageValue } from '@/utils/storage'
import { generatedVersionIndexStorage, generatedVersionsStorage } from './storage'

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
  const versionsItem = generatedVersionsStorage(storageKey)
  const versionIndexItem = generatedVersionIndexStorage(storageKey)
  const versions = useStorageValue(versionsItem)
  const storedVersionIndex = useStorageValue(versionIndexItem)

  // The stored index can come from a longer history that has since been capped or cleared.
  const currentVersionIndex = Math.min(storedVersionIndex, Math.max(versions.length - 1, 0))

  const addVersion = (version: WorkflowGenerateResponse) => {
    versionsItem.set((current) => [...current, version].slice(-MAX_VERSIONS))
    versionIndexItem.set(versionsItem.get().length - 1)
  }

  return {
    versions,
    addVersion,
    currentVersionIndex,
    setCurrentVersionIndex: versionIndexItem.set,
    current: versions[currentVersionIndex],
  }
}

export default useGenGraph
