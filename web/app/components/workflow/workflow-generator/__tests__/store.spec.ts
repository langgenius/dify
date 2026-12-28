import { generatedWorkflowHistoryStorage } from '../storage'
import { useWorkflowGeneratorStore as store } from '../store'

const originalRemoveItem = sessionStorage.removeItem

beforeEach(() => {
  store.setState(store.getInitialState(), true)
  sessionStorage.clear()
})
afterEach(() => {
  Object.defineProperty(sessionStorage, 'removeItem', {
    value: originalRemoveItem,
    configurable: true,
    writable: true,
  })
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  sessionStorage.clear()
  store.setState(store.getInitialState(), true)
})

it('replaces Studio context when opening a new-app session', () => {
  store.getState().openGenerator({
    mode: 'workflow',
    intent: 'refine',
    currentAppId: 'app-1',
    currentAppMode: 'workflow',
    initialInstruction: 'Refine this graph',
    autoMode: true,
  })
  store.getState().closeGenerator()
  expect(store.getState()).toMatchObject({ isOpen: false, currentAppId: 'app-1', intent: 'refine' })
  store.getState().openGenerator({ mode: 'advanced-chat' })
  expect(store.getState()).toMatchObject({
    isOpen: true,
    mode: 'advanced-chat',
    currentAppId: null,
    currentAppMode: null,
    intent: 'create',
    initialInstruction: '',
    autoMode: false,
  })
})

it('clears only the opened mode’s new-app history and preserves Studio history', () => {
  const newHistory = 'workflow-gen-workflow-new-history'
  const otherMode = 'workflow-gen-advanced-chat-new-history'
  const studio = 'workflow-gen-workflow-app-42-history'
  sessionStorage.setItem(newHistory, JSON.stringify({ versions: [], index: 0 }))
  sessionStorage.setItem(otherMode, 'chat history')
  sessionStorage.setItem(studio, 'studio history')
  store
    .getState()
    .openGenerator({ mode: 'workflow', currentAppId: 'app-42', currentAppMode: 'workflow' })
  expect(sessionStorage.getItem(studio)).toBe('studio history')
  expect(sessionStorage.getItem(newHistory)).not.toBeNull()
  store.getState().openGenerator({ mode: 'workflow' })
  expect(sessionStorage.getItem(newHistory)).toBeNull()
  expect(sessionStorage.getItem(otherMode)).toBe('chat history')
  expect(sessionStorage.getItem(studio)).toBe('studio history')
})

it('still opens with an empty history when storage access is denied', () => {
  const history = generatedWorkflowHistoryStorage('advanced-chat-new')
  history.set({
    versions: [{ graph: { nodes: [], edges: [], viewport: { x: 0, y: 0, zoom: 1 } } }],
    index: 0,
  })
  expect(history.get().versions).toHaveLength(1)
  vi.spyOn(sessionStorage, 'removeItem').mockImplementation(() => {
    throw new Error('Access denied')
  })
  store.getState().openGenerator({ mode: 'advanced-chat' })
  expect(store.getState()).toMatchObject({ isOpen: true, mode: 'advanced-chat' })
  expect(sessionStorage.getItem('workflow-gen-advanced-chat-new-history')).not.toBeNull()
  expect(history.get()).toEqual({ versions: [], index: 0 })
})

it('can open without a browser window', () => {
  vi.stubGlobal('window', undefined)
  store.getState().openGenerator({ mode: 'workflow' })
  expect(store.getState().isOpen).toBe(true)
})
