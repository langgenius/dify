import { createStore } from 'jotai'
import { documentsKnowledgeSpaceIdAtom } from '../../state/inputs'
import {
  dismissBackgroundTaskAtom,
  dismissedBackgroundTaskIdsAtom,
  restoreBackgroundTaskAtom,
} from '../storage'

const STORAGE_KEY = 'dify-new-knowledge-background-task-dismissals'

const createSpaceStore = (knowledgeSpaceId: string) => {
  const store = createStore()
  store.set(documentsKnowledgeSpaceIdAtom, knowledgeSpaceId)
  return store
}

const seedDismissals = (dismissals: unknown) =>
  window.localStorage.setItem(STORAGE_KEY, JSON.stringify(dismissals))

const readDismissals = () => JSON.parse(window.localStorage.getItem(STORAGE_KEY) ?? 'null')

describe('background task dismissal storage', () => {
  beforeEach(() => {
    window.localStorage.clear()
  })

  it('restores a task in the explicitly provided knowledge space even after the active space changes', () => {
    const store = createStore()

    store.set(documentsKnowledgeSpaceIdAtom, 'space-1')
    store.set(dismissBackgroundTaskAtom, 'failed-task')
    expect(store.get(dismissedBackgroundTaskIdsAtom).has('failed-task')).toBe(true)

    store.set(documentsKnowledgeSpaceIdAtom, 'space-2')
    store.set(dismissBackgroundTaskAtom, 'failed-task')
    expect(store.get(dismissedBackgroundTaskIdsAtom).has('failed-task')).toBe(true)

    store.set(restoreBackgroundTaskAtom, {
      knowledgeSpaceId: 'space-1',
      taskId: 'failed-task',
    })

    expect(store.get(dismissedBackgroundTaskIdsAtom).has('failed-task')).toBe(true)

    store.set(documentsKnowledgeSpaceIdAtom, 'space-1')
    expect(store.get(dismissedBackgroundTaskIdsAtom).has('failed-task')).toBe(false)
  })

  it('reads stored dismissals before anything subscribes', () => {
    seedDismissals({ 'space-1': ['task-1'] })

    const store = createSpaceStore('space-1')

    expect([...store.get(dismissedBackgroundTaskIdsAtom)]).toEqual(['task-1'])
  })

  it('keeps the other stored dismissals when changing one before anything subscribes', () => {
    seedDismissals({ 'space-1': ['task-1', 'task-2'], 'space-2': ['task-3'] })

    createSpaceStore('space-1').set(restoreBackgroundTaskAtom, {
      knowledgeSpaceId: 'space-1',
      taskId: 'task-1',
    })
    expect(readDismissals()).toEqual({ 'space-1': ['task-2'], 'space-2': ['task-3'] })

    createSpaceStore('space-1').set(dismissBackgroundTaskAtom, 'task-4')
    expect(readDismissals()).toEqual({ 'space-1': ['task-4', 'task-2'], 'space-2': ['task-3'] })
  })

  it('shows a task again when it is restored while the documents page is closed', () => {
    seedDismissals({ 'space-1': ['task-1', 'task-2'] })
    const store = createSpaceStore('space-1')
    const unsubscribe = store.sub(dismissedBackgroundTaskIdsAtom, () => {})
    unsubscribe()

    store.set(restoreBackgroundTaskAtom, { knowledgeSpaceId: 'space-1', taskId: 'task-1' })
    store.sub(dismissedBackgroundTaskIdsAtom, () => {})

    expect([...store.get(dismissedBackgroundTaskIdsAtom)]).toEqual(['task-2'])
  })

  it('follows changes from another tab, including those made while unsubscribed', () => {
    seedDismissals({ 'space-1': ['task-1'] })
    const store = createSpaceStore('space-1')
    const unsubscribe = store.sub(dismissedBackgroundTaskIdsAtom, () => {})

    seedDismissals({ 'space-1': ['task-2'] })
    window.dispatchEvent(
      new StorageEvent('storage', { key: STORAGE_KEY, storageArea: window.localStorage }),
    )
    expect([...store.get(dismissedBackgroundTaskIdsAtom)]).toEqual(['task-2'])

    unsubscribe()
    seedDismissals({ 'space-1': ['task-3'] })
    store.sub(dismissedBackgroundTaskIdsAtom, () => {})
    expect([...store.get(dismissedBackgroundTaskIdsAtom)]).toEqual(['task-3'])
  })

  it('ignores an unusable space without discarding the others', () => {
    seedDismissals({ 'space-1': 'broken', 'space-2': ['task-2'] })
    const store = createSpaceStore('space-1')
    expect(store.get(dismissedBackgroundTaskIdsAtom).size).toBe(0)

    store.set(dismissBackgroundTaskAtom, 'task-1')

    expect(readDismissals()).toEqual({ 'space-1': ['task-1'], 'space-2': ['task-2'] })
  })
})
