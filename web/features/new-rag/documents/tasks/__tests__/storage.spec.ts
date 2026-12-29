import { createStore } from 'jotai'
import { documentsKnowledgeSpaceIdAtom } from '../../state/inputs'
import {
  dismissBackgroundTask,
  dismissedBackgroundTaskIdsAtom,
  restoreBackgroundTask,
} from '../storage'

const STORAGE_KEY = 'dify-new-knowledge-background-task-dismissals'

const seedDismissals = (dismissals: unknown) =>
  window.localStorage.setItem(STORAGE_KEY, JSON.stringify(dismissals))

const readDismissals = () => JSON.parse(window.localStorage.getItem(STORAGE_KEY) ?? 'null')

const openSpace = (knowledgeSpaceId: string, store = createStore()) => {
  store.set(documentsKnowledgeSpaceIdAtom, knowledgeSpaceId)
  const close = store.sub(dismissedBackgroundTaskIdsAtom, () => {})
  onTestFinished(close)
  return { close, store, dismissedIds: () => [...store.get(dismissedBackgroundTaskIdsAtom)] }
}

describe('background task dismissal storage', () => {
  beforeEach(() => {
    window.localStorage.clear()
  })

  it('restores a task only in the given knowledge space', () => {
    const { store, dismissedIds } = openSpace('space-1')
    dismissBackgroundTask({ knowledgeSpaceId: 'space-1', taskId: 'failed-task' })
    dismissBackgroundTask({ knowledgeSpaceId: 'space-2', taskId: 'failed-task' })
    expect(dismissedIds()).toEqual(['failed-task'])

    store.set(documentsKnowledgeSpaceIdAtom, 'space-2')
    restoreBackgroundTask({ knowledgeSpaceId: 'space-1', taskId: 'failed-task' })
    expect(dismissedIds()).toEqual(['failed-task'])

    store.set(documentsKnowledgeSpaceIdAtom, 'space-1')
    expect(dismissedIds()).toEqual([])
  })

  it('reads stored dismissals on the first read, before the page subscribes', () => {
    seedDismissals({ 'space-1': ['task-1'] })
    const store = createStore()
    store.set(documentsKnowledgeSpaceIdAtom, 'space-1')

    expect([...store.get(dismissedBackgroundTaskIdsAtom)]).toEqual(['task-1'])
  })

  it('keeps the other stored dismissals when changing one', () => {
    seedDismissals({ 'space-1': ['task-1', 'task-2'], 'space-2': ['task-3'] })

    restoreBackgroundTask({ knowledgeSpaceId: 'space-1', taskId: 'task-1' })
    expect(readDismissals()).toEqual({ 'space-1': ['task-2'], 'space-2': ['task-3'] })

    dismissBackgroundTask({ knowledgeSpaceId: 'space-1', taskId: 'task-4' })
    expect(readDismissals()).toEqual({ 'space-1': ['task-4', 'task-2'], 'space-2': ['task-3'] })
  })

  it('shows a task again when it is restored while the documents page is closed', () => {
    seedDismissals({ 'space-1': ['task-1', 'task-2'] })
    const { close, store } = openSpace('space-1')
    close()

    restoreBackgroundTask({ knowledgeSpaceId: 'space-1', taskId: 'task-1' })

    expect(openSpace('space-1', store).dismissedIds()).toEqual(['task-2'])
  })

  it('follows changes from another tab', () => {
    seedDismissals({ 'space-1': ['task-1'] })
    const { dismissedIds } = openSpace('space-1')

    seedDismissals({ 'space-1': ['task-2'] })
    window.dispatchEvent(
      new StorageEvent('storage', { key: STORAGE_KEY, storageArea: window.localStorage }),
    )

    expect(dismissedIds()).toEqual(['task-2'])
  })

  it('ignores an unusable space without discarding the others', () => {
    seedDismissals({ 'space-1': 'broken', 'space-2': ['task-2'] })
    const { dismissedIds } = openSpace('space-1')
    expect(dismissedIds()).toEqual([])

    dismissBackgroundTask({ knowledgeSpaceId: 'space-1', taskId: 'task-1' })

    expect(dismissedIds()).toEqual(['task-1'])
    expect(readDismissals()).toEqual({ 'space-1': ['task-1'], 'space-2': ['task-2'] })
  })
})
