import { createStore } from 'jotai'
import { documentsKnowledgeSpaceIdAtom } from '../../state/inputs'
import {
  dismissBackgroundTaskAtom,
  dismissedBackgroundTaskIdsAtom,
  restoreBackgroundTaskAtom,
} from '../storage'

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
})
