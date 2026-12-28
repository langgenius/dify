import { act, render, renderHook, screen } from '@testing-library/react'
import { createElement } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { useCountdown } from './use-countdown'

function CountdownDisplay({ durationMs, onEnd }: { durationMs: number; onEnd?: () => void }) {
  const timeLeft = useCountdown(durationMs, onEnd)
  return createElement('output', null, timeLeft)
}

describe('useCountdown', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('counts down to 0 and invokes onEnd once', () => {
    const onEnd = vi.fn()
    const { result } = renderHook(() => useCountdown(3000, onEnd))

    expect(result.current).toBe(3000)

    act(() => {
      vi.advanceTimersByTime(1000)
    })
    expect(result.current).toBe(2000)
    expect(onEnd).not.toHaveBeenCalled()

    act(() => {
      vi.advanceTimersByTime(2000)
    })
    expect(result.current).toBe(0)
    expect(onEnd).toHaveBeenCalledOnce()

    act(() => {
      vi.advanceTimersByTime(3000)
    })
    expect(result.current).toBe(0)
    expect(onEnd).toHaveBeenCalledOnce()
  })

  it.each([0, -1000, Number.NaN, Number.POSITIVE_INFINITY, Number.NEGATIVE_INFINITY])(
    'does not start a timer or invoke onEnd for invalid duration %s',
    (durationMs) => {
      const onEnd = vi.fn()
      const { result } = renderHook(() => useCountdown(durationMs, onEnd))

      expect(result.current).toBe(0)
      expect(vi.getTimerCount()).toBe(0)

      act(() => {
        vi.advanceTimersByTime(5000)
      })
      expect(result.current).toBe(0)
      expect(onEnd).not.toHaveBeenCalled()
    },
  )

  it('always invokes the latest onEnd callback without restarting the timer', () => {
    const firstOnEnd = vi.fn()
    const latestOnEnd = vi.fn()
    const { result, rerender } = renderHook(({ onEnd }) => useCountdown(3000, onEnd), {
      initialProps: { onEnd: firstOnEnd },
    })

    act(() => {
      vi.advanceTimersByTime(1000)
    })
    expect(result.current).toBe(2000)

    rerender({ onEnd: latestOnEnd })
    expect(result.current).toBe(2000)

    act(() => {
      vi.advanceTimersByTime(2000)
    })
    expect(result.current).toBe(0)
    expect(firstOnEnd).not.toHaveBeenCalled()
    expect(latestOnEnd).toHaveBeenCalledOnce()
  })

  it('clears the interval on unmount before expiry without invoking onEnd', () => {
    const onEnd = vi.fn()
    const { unmount } = renderHook(() => useCountdown(3000, onEnd))

    act(() => {
      vi.advanceTimersByTime(1000)
    })
    expect(vi.getTimerCount()).toBe(1)

    unmount()
    expect(vi.getTimerCount()).toBe(0)

    act(() => {
      vi.advanceTimersByTime(5000)
    })
    expect(onEnd).not.toHaveBeenCalled()
  })

  it('ignores durationMs updates after mount until remounted', () => {
    const onEnd = vi.fn()
    const { result, rerender } = renderHook(({ durationMs }) => useCountdown(durationMs, onEnd), {
      initialProps: { durationMs: 3000 },
    })

    act(() => {
      vi.advanceTimersByTime(1000)
    })
    expect(result.current).toBe(2000)

    rerender({ durationMs: 10_000 })
    expect(result.current).toBe(2000)

    act(() => {
      vi.advanceTimersByTime(2000)
    })
    expect(result.current).toBe(0)
    expect(onEnd).toHaveBeenCalledOnce()
  })

  it('starts a fresh countdown when remounted with a new key', () => {
    const firstOnEnd = vi.fn()
    const secondOnEnd = vi.fn()
    const { rerender } = render(
      createElement(CountdownDisplay, { key: 'first', durationMs: 3000, onEnd: firstOnEnd }),
    )

    expect(screen.getByRole('status')).toHaveTextContent('3000')

    act(() => {
      vi.advanceTimersByTime(2000)
    })
    expect(screen.getByRole('status')).toHaveTextContent('1000')

    rerender(
      createElement(CountdownDisplay, { key: 'second', durationMs: 4000, onEnd: secondOnEnd }),
    )
    expect(screen.getByRole('status')).toHaveTextContent('4000')

    act(() => {
      vi.advanceTimersByTime(2000)
    })
    expect(screen.getByRole('status')).toHaveTextContent('2000')
    expect(firstOnEnd).not.toHaveBeenCalled()
    expect(secondOnEnd).not.toHaveBeenCalled()

    act(() => {
      vi.advanceTimersByTime(2000)
    })
    expect(screen.getByRole('status')).toHaveTextContent('0')
    expect(firstOnEnd).not.toHaveBeenCalled()
    expect(secondOnEnd).toHaveBeenCalledOnce()
  })
})
