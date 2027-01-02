import type * as ZustandExportedTypes from 'zustand'

// oxlint-disable-next-line node/no-top-level-await -- Vitest module mock requires top-level await to load real zustand exports before synchronous wrapper exports.
const actualZustand = await vi.importActual<typeof ZustandExportedTypes>('zustand')
const actualCreate = actualZustand.create
const actualCreateStore = actualZustand.createStore

export const useStore = actualZustand.useStore

export const storeResetFns = new Set<() => void>()

const createUncurried = <T>(stateCreator: ZustandExportedTypes.StateCreator<T>) => {
  const store = actualCreate(stateCreator)
  const initialState = store.getInitialState()
  storeResetFns.add(() => {
    store.setState(initialState, true)
  })
  return store
}

export const create = (<T>(stateCreator: ZustandExportedTypes.StateCreator<T>) => {
  return typeof stateCreator === 'function' ? createUncurried(stateCreator) : createUncurried
}) as typeof ZustandExportedTypes.create

const createStoreUncurried = <T>(stateCreator: ZustandExportedTypes.StateCreator<T>) => {
  const store = actualCreateStore(stateCreator)
  const initialState = store.getInitialState()
  storeResetFns.add(() => {
    store.setState(initialState, true)
  })
  return store
}

export const createStore = (<T>(stateCreator: ZustandExportedTypes.StateCreator<T>) => {
  return typeof stateCreator === 'function'
    ? createStoreUncurried(stateCreator)
    : createStoreUncurried
}) as typeof ZustandExportedTypes.createStore

const isReactActEnvironment = () =>
  Boolean(
    (globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT?: boolean })
      .IS_REACT_ACT_ENVIRONMENT,
  )

afterEach(async () => {
  if (!storeResetFns.size) return

  const resetAll = () => {
    storeResetFns.forEach((resetFn) => {
      resetFn()
    })
  }

  if (typeof document !== 'undefined' && isReactActEnvironment()) {
    const { act } = await import('@testing-library/react/pure')
    act(resetAll)
    return
  }

  resetAll()
})
