import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { useCountdown } from './use-countdown'

describe('useCountdown', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('stays at 0 without firing onEnd when leftTime is omitted or non-positive', () => {
    const onEnd = vi.fn()
    const { result, rerender } = renderHook(
      ({ leftTime }: { leftTime?: number }) => useCountdown({ leftTime, onEnd }),
      { initialProps: { leftTime: undefined as number | undefined } },
    )

    expect(result.current).toBe(0)
    act(() => {
      vi.advanceTimersByTime(5000)
    })
    expect(result.current).toBe(0)
    expect(onEnd).not.toHaveBeenCalled()

    rerender({ leftTime: 0 })
    act(() => {
      vi.advanceTimersByTime(5000)
    })
    expect(result.current).toBe(0)
    expect(onEnd).not.toHaveBeenCalled()

    rerender({ leftTime: -1000 })
    act(() => {
      vi.advanceTimersByTime(5000)
    })
    expect(result.current).toBe(0)
    expect(onEnd).not.toHaveBeenCalled()
  })

  it('counts down to 0 and invokes the latest onEnd callback once', () => {
    const firstOnEnd = vi.fn()
    const latestOnEnd = vi.fn()
    const { result, rerender } = renderHook(
      ({ onEnd }) => useCountdown({ leftTime: 3000, onEnd }),
      { initialProps: { onEnd: firstOnEnd } },
    )

    expect(result.current).toBe(3000)

    act(() => {
      vi.advanceTimersByTime(1000)
    })
    expect(result.current).toBe(2000)

    // Updating onEnd must not restart the active countdown.
    rerender({ onEnd: latestOnEnd })

    act(() => {
      vi.advanceTimersByTime(2000)
    })
    expect(result.current).toBe(0)
    expect(firstOnEnd).not.toHaveBeenCalled()
    expect(latestOnEnd).toHaveBeenCalledOnce()

    act(() => {
      vi.advanceTimersByTime(3000)
    })
    expect(latestOnEnd).toHaveBeenCalledOnce()
  })

  it('starts when leftTime transitions from undefined or 0 to a positive duration and stops when reset to 0', () => {
    const onEnd = vi.fn()
    const { result, rerender } = renderHook(
      ({ leftTime }: { leftTime?: number }) => useCountdown({ leftTime, onEnd }),
      { initialProps: { leftTime: undefined as number | undefined } },
    )

    expect(result.current).toBe(0)

    rerender({ leftTime: 5000 })
    expect(result.current).toBe(5000)

    act(() => {
      vi.advanceTimersByTime(2000)
    })
    expect(result.current).toBe(3000)

    // Stopping early resets to 0 without firing onEnd.
    rerender({ leftTime: 0 })
    expect(result.current).toBe(0)
    act(() => {
      vi.advanceTimersByTime(5000)
    })
    expect(onEnd).not.toHaveBeenCalled()

    // Restarting from 0 works cleanly.
    rerender({ leftTime: 2000 })
    expect(result.current).toBe(2000)
    act(() => {
      vi.advanceTimersByTime(2000)
    })
    expect(result.current).toBe(0)
    expect(onEnd).toHaveBeenCalledOnce()
  })

  it('clears the interval on unmount without invoking onEnd', () => {
    const onEnd = vi.fn()
    const { unmount } = renderHook(() => useCountdown({ leftTime: 3000, onEnd }))

    act(() => {
      vi.advanceTimersByTime(1000)
    })
    unmount()

    act(() => {
      vi.advanceTimersByTime(5000)
    })
    expect(onEnd).not.toHaveBeenCalled()
  })
})
