import { act, renderHook } from '@testing-library/react'
import { isBoolean, isNumber, isString } from 'es-toolkit/predicate'
import {
  createLocalStorageItem,
  createSessionStorageItem,
  createStorageItemFamily,
  createStrictSessionStorageTextItem,
  isOneOf,
  useStorageValue,
} from './storage'

const isStringList = (stored: unknown): stored is string[] =>
  Array.isArray(stored) && stored.every(isString)

/** Changes storage the way another tab does: this tab only hears about it from the event. */
const writeFromAnotherTab = (key: string, text: string) => {
  localStorage.setItem(key, text)
  window.dispatchEvent(new StorageEvent('storage', { key, storageArea: localStorage }))
}

describe('storage items', () => {
  afterEach(() => {
    vi.restoreAllMocks()
    sessionStorage.clear()
  })

  describe('reading', () => {
    it('reads the default without storing it', () => {
      const item = createLocalStorageItem('read-default', { is: isStringList, defaultValue: ['a'] })

      const { result } = renderHook(() => useStorageValue(item))

      expect(result.current).toEqual(['a'])
      expect(item.get()).toEqual(['a'])
      expect(localStorage.getItem('read-default')).toBeNull()
    })

    it('reads null when the item has no default', () => {
      const item = createLocalStorageItem('read-null', { is: isNumber })

      expect(item.get()).toBeNull()
    })

    it.each([
      { name: 'text that is not JSON', text: '{broken' },
      { name: 'a value the guard rejects', text: '{"a":1}' },
      { name: 'a stored null', text: 'null' },
    ])('reads the default for $name', ({ text }) => {
      localStorage.setItem('read-unusable', text)
      const item = createLocalStorageItem('read-unusable', { is: isStringList, defaultValue: [] })

      expect(item.get()).toEqual([])
    })

    it('returns the same object while the stored text is unchanged', () => {
      localStorage.setItem('read-stable', '["a"]')
      const item = createLocalStorageItem('read-stable', { is: isStringList, defaultValue: [] })
      const { result, rerender } = renderHook(() => useStorageValue(item))
      const first = result.current

      rerender()

      expect(first).toEqual(['a'])
      expect(result.current).toBe(first)
    })
  })

  describe('writing', () => {
    it('renders the new value in every component of the tab', () => {
      const item = createLocalStorageItem('write-shared', { is: isNumber, defaultValue: 0 })
      const first = renderHook(() => useStorageValue(item))
      const second = renderHook(() => useStorageValue(item))

      act(() => item.set(2))

      expect(first.result.current).toBe(2)
      expect(second.result.current).toBe(2)
      expect(localStorage.getItem('write-shared')).toBe('2')
    })

    it('gives updaters the latest stored value', () => {
      const item = createLocalStorageItem('write-updater', { is: isStringList, defaultValue: [] })
      renderHook(() => useStorageValue(item))
      // Stored by another tab whose event has not arrived yet.
      localStorage.setItem('write-updater', '["other tab"]')

      act(() => {
        item.set((current) => [...current, 'first'])
        item.set((current) => [...current, 'second'])
      })

      expect(item.get()).toEqual(['other tab', 'first', 'second'])
    })

    it('does not notify for an unchanged value or after unsubscribing', () => {
      const item = createLocalStorageItem('write-notify', { is: isNumber, defaultValue: 0 })
      const listener = vi.fn()
      const unsubscribe = item.subscribe(listener)
      item.set(1)
      expect(listener).toHaveBeenCalledOnce()

      item.set(1)
      unsubscribe()
      item.set(2)

      expect(listener).toHaveBeenCalledOnce()
    })

    it('stores a value equal to the default when it is set explicitly', () => {
      const item = createLocalStorageItem('write-default', { is: isBoolean, defaultValue: false })

      item.set(false)

      expect(localStorage.getItem('write-default')).toBe('false')
    })

    it('returns to the default after a reset', () => {
      const item = createLocalStorageItem('write-reset', { is: isNumber, defaultValue: 1 })
      const { result } = renderHook(() => useStorageValue(item))
      act(() => item.set(5))
      expect(result.current).toBe(5)

      act(() => item.reset())

      expect(result.current).toBe(1)
      expect(localStorage.getItem('write-reset')).toBeNull()
    })

    it('stores text items without JSON quotes', () => {
      const item = createLocalStorageItem('write-text', {
        is: isOneOf('light', 'dark'),
        format: 'text',
      })

      item.set('dark')

      expect(localStorage.getItem('write-text')).toBe('dark')
      expect(item.get()).toBe('dark')
      localStorage.setItem('write-text', 'sepia')
      expect(item.get()).toBeNull()
    })

    it('keeps session items out of local storage', () => {
      const item = createSessionStorageItem('write-session', { is: isNumber, defaultValue: 0 })

      item.set(3)

      expect(sessionStorage.getItem('write-session')).toBe('3')
      expect(localStorage.getItem('write-session')).toBeNull()
    })
  })

  describe('other tabs', () => {
    it('renders a value written by another tab', () => {
      const item = createLocalStorageItem('tabs-write', { is: isNumber, defaultValue: 0 })
      const { result } = renderHook(() => useStorageValue(item))

      act(() => writeFromAnotherTab('tabs-write', '7'))

      expect(result.current).toBe(7)
    })

    it('renders defaults after another tab clears storage', () => {
      const item = createLocalStorageItem('tabs-clear', { is: isNumber, defaultValue: 0 })
      item.set(7)
      const { result } = renderHook(() => useStorageValue(item))
      expect(result.current).toBe(7)

      act(() => {
        localStorage.clear()
        window.dispatchEvent(new StorageEvent('storage', { key: null, storageArea: localStorage }))
      })

      expect(result.current).toBe(0)
    })
  })

  describe('when the browser refuses storage', () => {
    it('keeps a refused write for this page until another tab changes the key', () => {
      const item = createLocalStorageItem('refused-write', { is: isNumber, defaultValue: 0 })
      item.set(1)
      const { result } = renderHook(() => useStorageValue(item))
      const setItem = vi.spyOn(localStorage, 'setItem').mockImplementation(() => {
        throw new DOMException('full', 'QuotaExceededError')
      })

      act(() => item.set(2))

      expect(result.current).toBe(2)
      expect(localStorage.getItem('refused-write')).toBe('1')

      setItem.mockRestore()
      act(() => writeFromAnotherTab('refused-write', '3'))
      expect(result.current).toBe(3)
    })

    it('ignores the same key in the other storage area and clears refused writes with storage', () => {
      const item = createLocalStorageItem('refused-clear', { is: isNumber, defaultValue: 0 })
      vi.spyOn(localStorage, 'setItem').mockImplementationOnce(() => {
        throw new DOMException('full', 'QuotaExceededError')
      })
      item.set(2)

      window.dispatchEvent(
        new StorageEvent('storage', { key: 'refused-clear', storageArea: sessionStorage }),
      )
      expect(item.get()).toBe(2)

      window.dispatchEvent(new StorageEvent('storage', { key: null, storageArea: localStorage }))
      expect(item.get()).toBe(0)
    })

    it('hears other tabs after a refused write that nothing renders', async () => {
      vi.resetModules()
      const fresh = await import('./storage')
      const item = fresh.createLocalStorageItem('refused-unread', { is: isNumber, defaultValue: 0 })
      vi.spyOn(localStorage, 'setItem').mockImplementationOnce(() => {
        throw new DOMException('full', 'QuotaExceededError')
      })
      item.set(2)
      expect(item.get()).toBe(2)

      writeFromAnotherTab('refused-unread', '3')

      expect(item.get()).toBe(3)
    })

    it('stores a refused value when it is set again', () => {
      const item = createLocalStorageItem('refused-once', { is: isNumber, defaultValue: 0 })
      vi.spyOn(localStorage, 'setItem').mockImplementationOnce(() => {
        throw new DOMException('full', 'QuotaExceededError')
      })
      item.set(1)
      expect(item.get()).toBe(1)
      expect(localStorage.getItem('refused-once')).toBeNull()

      item.set(1)

      expect(localStorage.getItem('refused-once')).toBe('1')

      item.set(2)
      expect(item.get()).toBe(2)
    })

    it('works from memory when storage is blocked', () => {
      vi.spyOn(window, 'localStorage', 'get').mockImplementation(() => {
        throw new DOMException('blocked', 'SecurityError')
      })
      const item = createLocalStorageItem('refused-access', { is: isBoolean, defaultValue: false })
      const { result } = renderHook(() => useStorageValue(item))
      expect(result.current).toBe(false)

      act(() => item.set(true))

      expect(result.current).toBe(true)
    })
  })

  describe('families', () => {
    it('returns one item per id', () => {
      const drafts = createStorageItemFamily((id: string) =>
        createSessionStorageItem(`draft-${id}`, { is: isString, defaultValue: '' }),
      )

      drafts('a').set('text')

      expect(drafts('a')).toBe(drafts('a'))
      expect(drafts('a').get()).toBe('text')
      expect(drafts('b').get()).toBe('')
    })
  })

  describe('strict session storage text items', () => {
    it('reads, writes, and resets raw text without JSON quoting', () => {
      const item = createStrictSessionStorageTextItem('strict-text')

      expect(item.get()).toBeNull()
      expect(item.set('?tab=all')).toBe(true)
      expect(sessionStorage.getItem('strict-text')).toBe('?tab=all')
      expect(item.get()).toBe('?tab=all')

      item.reset()
      expect(sessionStorage.getItem('strict-text')).toBeNull()
      expect(item.get()).toBeNull()
    })

    it('reports refused writes as false without keeping an in-memory fallback', () => {
      const item = createStrictSessionStorageTextItem('strict-refused')
      vi.spyOn(sessionStorage, 'setItem').mockImplementation(() => {
        throw new DOMException('full', 'QuotaExceededError')
      })

      expect(item.set('marker')).toBe(false)
      expect(item.get()).toBeNull()
    })

    it('handles blocked sessionStorage reads and removals safely', () => {
      const item = createStrictSessionStorageTextItem('strict-blocked')
      vi.spyOn(window, 'sessionStorage', 'get').mockImplementation(() => {
        throw new DOMException('blocked', 'SecurityError')
      })

      expect(item.get()).toBeNull()
      expect(item.set('marker')).toBe(false)
      expect(() => item.reset()).not.toThrow()
    })
  })

  it('infers value types from the guard', () => {
    const optional = createLocalStorageItem('types-optional', {
      is: isOneOf('x', 'y'),
      format: 'text',
    })
    const list = createLocalStorageItem('types-list', { is: isStringList, defaultValue: [] })

    expectTypeOf(optional.get()).toEqualTypeOf<'x' | 'y' | null>()
    expectTypeOf(list.get()).toEqualTypeOf<string[]>()
    expectTypeOf(optional.set)
      .parameter(0)
      .toEqualTypeOf<'x' | 'y' | ((current: 'x' | 'y' | null) => 'x' | 'y')>()
    // @ts-expect-error The default must have the guarded type.
    createLocalStorageItem('types-default', { is: isNumber, defaultValue: '0' })
    const mismatched = { is: isNumber, defaultValue: '0' }
    // @ts-expect-error A wrong default must not fall back to the overload without one.
    createLocalStorageItem('types-default-variable', mismatched)
    // @ts-expect-error Only strings can be stored as text.
    createLocalStorageItem('types-text', { is: isNumber, format: 'text' })
  })
})
