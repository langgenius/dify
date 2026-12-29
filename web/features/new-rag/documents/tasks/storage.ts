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

const dismissalsSnapshotAtom = atomWithLazy(() => backgroundTaskDismissalsStorage.get())
dismissalsSnapshotAtom.onMount = (setSnapshot) => {
  const syncSnapshot = () => setSnapshot(backgroundTaskDismissalsStorage.get())
  syncSnapshot()
  return backgroundTaskDismissalsStorage.subscribe(syncSnapshot)
}

const backgroundTaskDismissalsAtom = atom(
  (get) => get(dismissalsSnapshotAtom),
  (_get, set, update: (current: BackgroundTaskDismissals) => BackgroundTaskDismissals) => {
    backgroundTaskDismissalsStorage.set(update)
    set(dismissalsSnapshotAtom, backgroundTaskDismissalsStorage.get())
  },
)

export const dismissedBackgroundTaskIdsAtom = atom((get) => {
  const knowledgeSpaceId = get(documentsKnowledgeSpaceIdAtom)
  return new Set(getDismissedTaskIds(get(backgroundTaskDismissalsAtom), knowledgeSpaceId))
})

export const dismissBackgroundTaskAtom = atom(null, (get, set, taskId: string) => {
  const knowledgeSpaceId = get(documentsKnowledgeSpaceIdAtom)
  set(backgroundTaskDismissalsAtom, (current) => {
    const taskIds = getDismissedTaskIds(current, knowledgeSpaceId)
    if (taskIds.includes(taskId)) return current

    return {
      ...current,
      [knowledgeSpaceId]: [taskId, ...taskIds].slice(0, MAX_DISMISSALS_PER_SPACE),
    }
  })
})

export const restoreBackgroundTaskAtom = atom(
  null,
  (_get, set, { knowledgeSpaceId, taskId }: { knowledgeSpaceId: string; taskId: string }) => {
    set(backgroundTaskDismissalsAtom, (current) => {
      const taskIds = getDismissedTaskIds(current, knowledgeSpaceId)
      if (!taskIds.includes(taskId)) return current

      const nextTaskIds = taskIds.filter((id) => id !== taskId)
      if (nextTaskIds.length) return { ...current, [knowledgeSpaceId]: nextTaskIds }

      const { [knowledgeSpaceId]: _removed, ...rest } = current
      return rest
    })
  },
)
