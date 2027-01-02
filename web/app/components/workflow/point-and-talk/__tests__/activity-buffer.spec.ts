// @vitest-environment node

import { createActivity } from '../activity-buffer'

// spec: workflow-point-and-talk/inspect-generation-activity
it('decays measured output during silence and isolates the next generation', () => {
  vi.useFakeTimers({ toFake: ['performance'] })
  try {
    const activity = createActivity()
    activity.push({ event: 'generation_progress', updates: 5, tokens_per_second: null })
    expect(activity.sample()).toMatchObject({ rate: null })
    activity.push({ event: 'generation_progress', updates: 2, tokens_per_second: 18 })
    const active = activity.sample()
    expect(active.bars.slice(-2)).toEqual([5, 2])
    expect(active.rate).toBe(18)
    vi.advanceTimersByTime(1500)
    const quiet = activity.sample()
    expect(quiet.bars.at(-1)).toBe(0)
    expect(quiet.rate).toBeNull()
    activity.push({ event: 'tool_started', tool: 'search_tools', sequence: 1 })
    activity.push({ event: 'tool_finished', sequence: 1, elapsed_ms: 12, success: true })
    expect(activity.sample().showTool).toBe(true)
    const next = createActivity().sample()
    expect(next.calls).toEqual([])
    expect(next.bars.every((value) => value === 0)).toBe(true)
  } finally {
    vi.useRealTimers()
  }
})
