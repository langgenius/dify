import { act, renderHook } from '@testing-library/react'
import { useDeferredCatalogEnabled } from '../use-deferred-catalog-enabled'

describe('useDeferredCatalogEnabled', () => {
  afterEach(() => {
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  it('starts disabled on initial render and enables when requestIdleCallback fires', () => {
    let scheduledCallback: IdleRequestCallback | undefined
    const cancelSpy = vi.fn()
    vi.stubGlobal(
      'requestIdleCallback',
      vi.fn((cb: IdleRequestCallback) => {
        scheduledCallback = cb
        return 42
      }),
    )
    vi.stubGlobal('cancelIdleCallback', cancelSpy)

    const { result, unmount } = renderHook(() => useDeferredCatalogEnabled())
    expect(result.current).toBe(false)
    expect(scheduledCallback).toBeDefined()

    act(() => {
      scheduledCallback?.({ didTimeout: false, timeRemaining: () => 50 })
    })
    expect(result.current).toBe(true)

    unmount()
    expect(cancelSpy).toHaveBeenCalledWith(42)
  })

  it('falls back to setTimeout when requestIdleCallback is unavailable', () => {
    vi.useFakeTimers()
    vi.stubGlobal('requestIdleCallback', undefined)

    const { result } = renderHook(() => useDeferredCatalogEnabled())
    expect(result.current).toBe(false)

    act(() => {
      vi.runAllTimers()
    })
    expect(result.current).toBe(true)

    vi.useRealTimers()
  })

  it('stays disabled while enabled=false', () => {
    vi.useFakeTimers()
    vi.stubGlobal('requestIdleCallback', undefined)

    const { result, rerender } = renderHook(
      ({ enabled }: { enabled: boolean }) => useDeferredCatalogEnabled(enabled),
      { initialProps: { enabled: false } },
    )
    act(() => {
      vi.runAllTimers()
    })
    expect(result.current).toBe(false)

    rerender({ enabled: true })
    expect(result.current).toBe(false)
    act(() => {
      vi.runAllTimers()
    })
    expect(result.current).toBe(true)

    vi.useRealTimers()
  })
})
