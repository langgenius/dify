import { isPlainObject } from 'es-toolkit/predicate'
import { atom } from 'jotai'
import { atomWithLazy } from 'jotai/utils'
import { createLocalStorageItem } from '@/utils/storage'
import { documentsKnowledgeSpaceIdAtom } from '../state/inputs'

type BackgroundTaskDismissals = Record<string, string[]>

const MAX_DISMISSALS_PER_SPACE = 500

// Only the outer record is checked. An unusable space must not discard the others.
const isBackgroundTaskDismissals = (stored: unknown): stored is BackgroundTaskDismissals =>
  isPlainObject(stored)

const backgroundTaskDismissalsStorage = createLocalStorageItem(
  'dify-new-knowledge-background-task-dismissals',
  { is: isBackgroundTaskDismissals, defaultValue: {} },
)

const getDismissedTaskIds = (dismissals: BackgroundTaskDismissals, knowledgeSpaceId: string) => {
  const taskIds = dismissals[knowledgeSpaceId]
  return Array.isArray(taskIds) ? taskIds : []
}

const backgroundTaskDismissalsAtom = atomWithLazy(() => backgroundTaskDismissalsStorage.get())
backgroundTaskDismissalsAtom.onMount = (setDismissals) => {
  const syncDismissals = () => setDismissals(backgroundTaskDismissalsStorage.get())
  syncDismissals()
  return backgroundTaskDismissalsStorage.subscribe(syncDismissals)
}

export const dismissedBackgroundTaskIdsAtom = atom((get) => {
  const knowledgeSpaceId = get(documentsKnowledgeSpaceIdAtom)
  return new Set(getDismissedTaskIds(get(backgroundTaskDismissalsAtom), knowledgeSpaceId))
})

type BackgroundTaskDismissal = { knowledgeSpaceId: string; taskId: string }

export const dismissBackgroundTask = ({ knowledgeSpaceId, taskId }: BackgroundTaskDismissal) => {
  backgroundTaskDismissalsStorage.set((current) => {
    const taskIds = getDismissedTaskIds(current, knowledgeSpaceId)
    if (taskIds.includes(taskId)) return current

    return {
      ...current,
      [knowledgeSpaceId]: [taskId, ...taskIds].slice(0, MAX_DISMISSALS_PER_SPACE),
    }
  })
}

export const restoreBackgroundTask = ({ knowledgeSpaceId, taskId }: BackgroundTaskDismissal) => {
  backgroundTaskDismissalsStorage.set((current) => {
    const taskIds = getDismissedTaskIds(current, knowledgeSpaceId)
    if (!taskIds.includes(taskId)) return current

    const nextTaskIds = taskIds.filter((id) => id !== taskId)
    if (nextTaskIds.length) return { ...current, [knowledgeSpaceId]: nextTaskIds }

    const { [knowledgeSpaceId]: _removed, ...rest } = current
    return rest
  })
}
