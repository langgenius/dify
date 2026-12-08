import { useEffect, useState } from 'react'

/**
 * Latch completion true so a transient flip back to "not complete" never
 * re-opens a finished thought or restarts its elapsed timer.
 */
export const useLatchedCompletion = (complete: boolean) => {
  const [latchedComplete, setLatchedComplete] = useState(complete)
  if (complete && !latchedComplete) setLatchedComplete(true)
  return latchedComplete || complete
}

/**
 * Counts elapsed seconds every 100ms while an already-latched `isComplete`
 * flag is false. Initializing `isComplete = true` never starts the interval.
 */
export const useElapsedSeconds = (isComplete: boolean) => {
  const [startTime] = useState(() => Date.now())
  const [elapsedTime, setElapsedTime] = useState(0)
  const [hasStarted] = useState(() => !isComplete)

  useEffect(() => {
    if (isComplete) return

    const timer = setInterval(() => {
      setElapsedTime(Math.floor((Date.now() - startTime) / 100) / 10)
    }, 100)

    return () => {
      clearInterval(timer)
    }
  }, [startTime, isComplete])

  return { elapsedTime, hasStarted }
}

/**
 * Elapsed-time timer shared by the tagged-markdown `ThinkBlock` and the
 * stream-driven `ReasoningPanel`. Counts up every 100ms until `complete`
 * latches true, then freezes. Initializing complete=true (e.g. historical
 * conversations) never starts the timer.
 */
export const useElapsedTimer = (complete: boolean) => {
  const isComplete = useLatchedCompletion(complete)
  const { elapsedTime, hasStarted } = useElapsedSeconds(isComplete)

  return { elapsedTime, hasStarted, isComplete }
}
