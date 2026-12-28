import type { GenRes } from '@/service/debug'
import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import useGenData from '../use-gen-data'

const originalSetItem = sessionStorage.setItem

const clearSessionStorage = () => {
  Object.defineProperty(sessionStorage, 'setItem', {
    value: originalSetItem,
    configurable: true,
    writable: true,
  })
  sessionStorage.clear()
  window.dispatchEvent(new StorageEvent('storage', { key: null, storageArea: sessionStorage }))
}

describe('useGenData', () => {
  beforeEach(() => {
    clearSessionStorage()
  })

  afterEach(() => {
    vi.restoreAllMocks()
    clearSessionStorage()
  })

  it('writes versions and index in one key, selects new versions, and restores per generator', () => {
    const versionOne = { modified: 'first version' } satisfies GenRes
    const versionTwo = { modified: 'second version' } satisfies GenRes
    const setItemSpy = vi.spyOn(sessionStorage, 'setItem')
    const { result, unmount } = renderHook(() => useGenData({ storageKey: 'prompt' }))

    expect(result.current.versions).toEqual([])
    act(() => {
      result.current.addVersion(versionOne)
    })

    expect(setItemSpy).toHaveBeenCalledTimes(1)
    expect(setItemSpy).toHaveBeenCalledWith(
      'gen-data-prompt-history',
      JSON.stringify({ versions: [versionOne], index: 0 }),
    )
    expect(result.current.versions).toEqual([versionOne])
    expect(result.current.current).toEqual(versionOne)

    act(() => {
      result.current.addVersion(versionTwo)
    })

    expect(setItemSpy).toHaveBeenCalledTimes(2)
    expect(result.current.versions).toEqual([versionOne, versionTwo])
    expect(result.current.currentVersionIndex).toBe(1)
    expect(result.current.current).toEqual(versionTwo)

    act(() => result.current.setCurrentVersionIndex(0))
    expect(result.current.current).toEqual(versionOne)
    unmount()

    const reopened = renderHook(() => useGenData({ storageKey: 'prompt' }))
    expect(reopened.result.current.versions).toEqual([versionOne, versionTwo])
    expect(reopened.result.current.current).toEqual(versionOne)
    const otherGenerator = renderHook(() => useGenData({ storageKey: 'code' }))
    expect(otherGenerator.result.current.versions).toEqual([])
  })

  it('selects the last version when several are added at once', () => {
    const { result } = renderHook(() => useGenData({ storageKey: 'batch' }))

    act(() => {
      result.current.addVersion({ modified: 'first' })
      result.current.addVersion({ modified: 'second' })
    })

    expect(result.current.versions).toHaveLength(2)
    expect(result.current.currentVersionIndex).toBe(1)
    expect(result.current.current).toEqual({ modified: 'second' })
  })

  it('clamps an out-of-bounds persisted index to the last version', () => {
    sessionStorage.setItem(
      'gen-data-clamped-history',
      JSON.stringify({ versions: [{ modified: 'only' }], index: 4 }),
    )

    const { result } = renderHook(() => useGenData({ storageKey: 'clamped' }))

    expect(result.current.currentVersionIndex).toBe(0)
    expect(result.current.current).toEqual({ modified: 'only' })
  })

  it.each([
    'not-json',
    JSON.stringify([]),
    JSON.stringify({ versions: 'invalid', index: 0 }),
    JSON.stringify({ versions: [{ modified: 123 }], index: 0 }),
    JSON.stringify({ versions: [{ modified: 'ok' }], index: '0' }),
    JSON.stringify({ versions: [{ modified: 'ok' }], index: -1 }),
    JSON.stringify({ versions: [{ modified: 'ok' }], index: 0.5 }),
  ])('falls back to empty history for invalid stored payload: %s', (payload) => {
    sessionStorage.setItem('gen-data-corrupt-history', payload)

    const { result } = renderHook(() => useGenData({ storageKey: 'corrupt' }))

    expect(result.current.versions).toEqual([])
    expect(result.current.currentVersionIndex).toBe(0)
    expect(result.current.current).toBeUndefined()
  })

  it('keeps working in memory when sessionStorage rejects writes', () => {
    vi.spyOn(sessionStorage, 'setItem').mockImplementation(() => {
      throw new Error('Quota exceeded')
    })
    const { result } = renderHook(() => useGenData({ storageKey: 'blocked' }))

    act(() => {
      result.current.addVersion({ modified: 'first' })
      result.current.addVersion({ modified: 'second' })
    })

    expect(result.current.versions).toHaveLength(2)
    expect(result.current.current).toEqual({ modified: 'second' })
  })
})
