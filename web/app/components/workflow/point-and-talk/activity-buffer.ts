import type {
  FragmentOutline,
  FragmentProgress,
  FragmentToolFinished,
  FragmentToolStarted,
} from '@dify/contracts/api/console/apps/types.gen'

type Call = FragmentToolStarted & { result?: FragmentToolFinished }

// One bounded buffer per generation. The canvas never re-renders for individual stream updates.
export function createActivity() {
  const started = performance.now()
  let calls: Call[] = []
  let outline: string[] = []
  let updates = 0
  let rate: number | null = null
  let lastOutput = -Infinity
  let showToolUntil = -Infinity
  let bars = Array.from({ length: 16 }, () => 0)
  return {
    push(frame: FragmentOutline | FragmentProgress | FragmentToolStarted | FragmentToolFinished) {
      if (frame.event === 'outline') {
        outline = frame.steps
      } else if (frame.event === 'generation_progress') {
        updates += frame.updates
        rate = frame.tokens_per_second
        lastOutput = performance.now()
        showToolUntil = -Infinity
      } else if (frame.event === 'tool_started') {
        calls = [...calls.slice(-2), frame]
        showToolUntil = Infinity
      } else if (frame.event === 'tool_finished') {
        calls = calls.map((call) =>
          call.sequence === frame.sequence ? { ...call, result: frame } : call,
        )
        // A fast lookup may start and finish between two paints.
        showToolUntil = performance.now() + 800
      }
    },
    sample() {
      const now = performance.now()
      bars = [...bars.slice(1), updates]
      updates = 0
      return {
        outline,
        calls,
        bars,
        rate: now - lastOutput < 1000 ? rate : null,
        elapsed: now - started,
        showTool: now < showToolUntil,
      }
    },
  }
}
