import { useElapsedSeconds } from './use-elapsed-timer'

type ThinkingElapsedLabelProps = {
  isComplete: boolean
  showWhenUnstarted?: boolean
}

/**
 * Leaf timer label for collapsible thinking blocks. Owns the 100ms elapsed
 * interval so periodic ticks only re-render this span, never the surrounding
 * disclosure or thought body content.
 */
const ThinkingElapsedLabel = ({
  isComplete,
  showWhenUnstarted = false,
}: ThinkingElapsedLabelProps) => {
  const { elapsedTime, hasStarted } = useElapsedSeconds(isComplete)

  if (!hasStarted && !showWhenUnstarted) return null

  return <span aria-hidden>({elapsedTime.toFixed(1)}s)</span>
}

export default ThinkingElapsedLabel
