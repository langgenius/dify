import { useSyncExternalStore } from 'react'

/**
 * One key in browser storage. It lives at module scope, outside React: read and write it anywhere,
 * and render its value with `useStorageValue`.
 */
export type StorageItem<T, Value extends T | null = T> = {
  /** The current value. It does not subscribe, so do not render from it. */
  get: () => Value
  /** An updater receives the latest stored value, not the last rendered one. */
  set: (next: T | ((current: Value) => T)) => void
  /** Deletes the key, so the item reads as its default again. */
  reset: () => void
  subscribe: (listener: () => void) => () => void
}

type StorageGuard<T> = {
  /**
   * Decides whether stored data can still be used. Another release, another tab or the user may have
   * written it, so anything this rejects reads as the default.
   */
  is: (stored: unknown) => stored is T
}

type JsonOptions<T> = StorageGuard<T> & { format?: 'json' }

/** Stores a string without JSON quotes, for keys that code outside this module reads. */
type TextOptions<T extends string> = StorageGuard<T> & { format: 'text' }

type NoDefaultValueOption = { defaultValue?: never }

type DefaultValueOption<T> = {
  /** What the item reads as while the key is absent or unusable. Reading never stores it. */
  defaultValue: NoInfer<T>
}

function createStorageArea(getStorage: () => Storage) {
  const listeners = new Map<string, Set<() => void>>()
  // Writes the browser refused, because storage is full or blocked. Each stands in for the stored
  // text until a write succeeds or another tab changes the key.
  const unsaved = new Map<string, string | null>()

  const handleStorageEvent = (event: StorageEvent) => {
    if (event.storageArea !== getStorage()) return

    if (event.key === null) {
      unsaved.clear()
      for (const keyListeners of listeners.values()) keyListeners.forEach((notify) => notify())
      return
    }
    unsaved.delete(event.key)
    listeners.get(event.key)?.forEach((notify) => notify())
  }

  // The browser ignores a listener it already has, so this can run any number of times.
  const listenToOtherTabs = () => window.addEventListener('storage', handleStorageEvent)

  const read = (key: string) => {
    const unsavedText = unsaved.get(key)
    if (unsavedText !== undefined) return unsavedText
    try {
      return getStorage().getItem(key)
    } catch {
      return null
    }
  }

  const write = (key: string, text: string | null) => {
    if (!unsaved.has(key) && text === read(key)) return
    try {
      if (text === null) getStorage().removeItem(key)
      else getStorage().setItem(key, text)
      unsaved.delete(key)
    } catch {
      unsaved.set(key, text)
      listenToOtherTabs()
    }
    listeners.get(key)?.forEach((notify) => notify())
  }

  const subscribe = (key: string, listener: () => void) => {
    listenToOtherTabs()
    const keyListeners = listeners.get(key) ?? new Set()
    listeners.set(key, keyListeners.add(listener))
    return () => {
      keyListeners.delete(listener)
    }
  }

  function createItem<T extends string>(
    key: string,
    options: TextOptions<T> & DefaultValueOption<T>,
  ): StorageItem<T>
  function createItem<T extends string>(
    key: string,
    options: TextOptions<T> & NoDefaultValueOption,
  ): StorageItem<T, T | null>
  function createItem<T>(
    key: string,
    options: JsonOptions<T> & DefaultValueOption<T>,
  ): StorageItem<T>
  function createItem<T>(
    key: string,
    options: JsonOptions<T> & NoDefaultValueOption,
  ): StorageItem<T, T | null>
  function createItem<T>(
    key: string,
    {
      is,
      format,
      defaultValue = null,
    }: StorageGuard<T> & { format?: 'json' | 'text'; defaultValue?: T | null },
  ): StorageItem<T, T | null> {
    const parse = (text: string | null) => {
      if (text === null) return defaultValue
      try {
        const stored: unknown = format === 'text' ? text : JSON.parse(text)
        return is(stored) ? stored : defaultValue
      } catch {
        return defaultValue
      }
    }

    // React compares snapshots by identity, so unchanged text must return the same object.
    let snapshot: { text: string | null; value: T | null } | undefined
    const get = () => {
      const text = read(key)
      if (!snapshot || snapshot.text !== text) snapshot = { text, value: parse(text) }
      return snapshot.value
    }

    return {
      get,
      set: (next) => {
        const value = typeof next === 'function' ? (next as (current: T | null) => T)(get()) : next
        write(key, format === 'text' ? String(value) : JSON.stringify(value))
      },
      reset: () => write(key, null),
      subscribe: (listener) => subscribe(key, listener),
    }
  }

  return createItem
}

/** For preferences and dismissals. Persists across visits and stays in sync between tabs. */
// oxlint-disable-next-line no-restricted-properties -- This module is the storage boundary.
export const createLocalStorageItem = createStorageArea(() => window.localStorage)

/** For work in progress. Belongs to one tab and ends with it. */
// oxlint-disable-next-line no-restricted-properties -- This module is the storage boundary.
const getSessionStorage = () => window.sessionStorage

/** For work in progress. Belongs to one tab and ends with it. */
export const createSessionStorageItem = createStorageArea(getSessionStorage)

/**
 * Direct session-storage text item without in-memory fallback, for handoff markers where a
 * refused write must be reported to the caller instead of retained in memory.
 */
export function createStrictSessionStorageTextItem(key: string) {
  return {
    get: (): string | null => {
      try {
        return typeof window === 'undefined' ? null : getSessionStorage().getItem(key)
      } catch {
        return null
      }
    },
    set: (value: string): boolean => {
      try {
        if (typeof window === 'undefined') return false
        getSessionStorage().setItem(key, value)
        return true
      } catch {
        return false
      }
    },
    reset: (): void => {
      try {
        if (typeof window === 'undefined') return
        getSessionStorage().removeItem(key)
      } catch {}
    },
  }
}

/** Items whose key depends on an id. The same id always returns the same item. */
export function createStorageItemFamily<Id extends string, Item>(createItem: (id: Id) => Item) {
  const items = new Map<Id, Item>()
  return (id: Id) => {
    const existing = items.get(id)
    if (existing) return existing
    const item = createItem(id)
    items.set(id, item)
    return item
  }
}

/** An `is` guard for a fixed set of strings. */
export const isOneOf =
  <const T extends string>(...values: T[]) =>
  (stored: unknown): stored is T =>
    values.some((value) => value === stored)

/** Renders the item's value, and renders again when this tab or another one changes it. */
export function useStorageValue<Value>(item: {
  get: () => Value
  subscribe: (listener: () => void) => () => void
}): Value {
  return useSyncExternalStore(item.subscribe, item.get)
}
