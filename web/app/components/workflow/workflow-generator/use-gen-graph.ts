import type { WorkflowGenerateResponse } from '@dify/contracts/api/console/workflow-generate/types.gen'
import { useStorageValue } from '@/utils/storage'
import { generatedWorkflowHistoryStorage } from './storage'

const MAX_VERSIONS = 10

type Params = {
  storageKey: string
}

const useGenGraph = ({ storageKey }: Params) => {
  const historyItem = generatedWorkflowHistoryStorage(storageKey)
  const { versions, index } = useStorageValue(historyItem)

  const currentVersionIndex = Math.min(Math.max(index, 0), Math.max(versions.length - 1, 0))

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
