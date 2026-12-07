'use client'
import { useEffect, useEffectEvent, useState } from 'react'

export type UseCountdownOptions = {
  leftTime?: number
  interval?: number
  onEnd?: () => void
}

const normalizeLeftTime = (leftTime?: number) =>
  typeof leftTime === 'number' && Number.isFinite(leftTime) && leftTime > 0 ? leftTime : 0

export const useCountdown = ({ leftTime, interval = 1000, onEnd }: UseCountdownOptions = {}) => {
  const duration = normalizeLeftTime(leftTime)
  const [prevDuration, setPrevDuration] = useState(duration)
  const [timeLeft, setTimeLeft] = useState(duration)

  if (prevDuration !== duration) {
    setPrevDuration(duration)
    setTimeLeft(duration)
  }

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
    }, interval)

    return () => {
      clearInterval(timer)
    }
  }, [duration, interval])

  return timeLeft
}
