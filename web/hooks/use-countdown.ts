'use client'
import { useEffect, useEffectEvent, useState } from 'react'

const TICK_INTERVAL_MS = 1000

const normalizeDuration = (durationMs: number) =>
  Number.isFinite(durationMs) && durationMs > 0 ? durationMs : 0

/**
 * Mount-scoped countdown timer. Captures `durationMs` on mount and ticks down to `0`,
 * invoking `onEnd` once on completion. Unmount and remount the owning component to stop or restart.
 */
export const useCountdown = (durationMs: number, onEnd?: () => void): number => {
  const [duration] = useState(() => normalizeDuration(durationMs))
  const [timeLeft, setTimeLeft] = useState(duration)

  const handleEnd = useEffectEvent(() => {
    onEnd?.()
  })

  useEffect(() => {
    if (duration <= 0) return

    const targetTime = Date.now() + duration
    const timer = setInterval(() => {
      const remaining = Math.max(0, targetTime - Date.now())
      setTimeLeft(remaining)
      if (remaining === 0) {
        clearInterval(timer)
        handleEnd()
      }
    }, TICK_INTERVAL_MS)

    return () => {
      clearInterval(timer)
    }
  }, [duration])

  return timeLeft
}
