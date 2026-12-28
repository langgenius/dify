export type TimelineState = {
  readonly seconds: number
  readonly duration: number
  readonly playing: boolean
}

/** Selected values are compared with `Object.is`, so only primitives keep a subscriber quiet between changes. */
export type TimelineValue = string | number | boolean | null | undefined

export type TimelineSelector<T extends TimelineValue> = (state: TimelineState) => T

export type Timeline = {
  getState: () => TimelineState
  subscribe: (listener: () => void) => () => void
  play: () => void
  pause: () => void
  skip: () => void
  restart: () => void
  /** Moves to `seconds` within the timeline, keeping whether it plays. */
  seek: (seconds: number) => void
}

/** The longest step one frame may take, so a hidden tab picks up where it was. */
const maxFrameSeconds = 0.1

/**
 * A playback clock outside React state. It ticks on animation frames only while playing and
 * notifies subscribers, which select what they render or write it to the DOM themselves.
 * With `loop`, it wraps to the start instead of stopping at `duration`.
 */
export function createTimeline(duration: number, { loop = false } = {}): Timeline {
  let state: TimelineState = { seconds: 0, duration, playing: false }
  const listeners = new Set<() => void>()
  let frame = 0
  let last = 0

  const setState = (next: TimelineState) => {
    if (next.seconds === state.seconds && next.playing === state.playing) return
    state = next
    listeners.forEach((listener) => listener())
  }

  const cancel = () => {
    cancelAnimationFrame(frame)
    frame = 0
  }

  const tick = (now: number) => {
    const elapsed = state.seconds + Math.min(maxFrameSeconds, (now - last) / 1000)
    const seconds = loop && elapsed >= duration ? elapsed - duration : Math.min(duration, elapsed)
    last = now
    const playing = loop || seconds < duration
    frame = playing ? requestAnimationFrame(tick) : 0
    setState({ seconds, duration, playing })
  }

  const play = () => {
    if (state.playing || (!loop && state.seconds >= duration)) return
    last = performance.now()
    frame = requestAnimationFrame(tick)
    setState({ ...state, playing: true })
  }

  return {
    getState: () => state,
    subscribe: (listener) => {
      listeners.add(listener)
      return () => {
        listeners.delete(listener)
      }
    },
    play,
    pause: () => {
      cancel()
      setState({ ...state, playing: false })
    },
    skip: () => {
      cancel()
      setState({ seconds: duration, duration, playing: false })
    },
    restart: () => {
      cancel()
      setState({ seconds: 0, duration, playing: false })
      play()
    },
    seek: (seconds) => {
      setState({ ...state, seconds: Math.min(duration, Math.max(0, seconds)) })
    },
  }
}

export const isPlaying: TimelineSelector<boolean> = (state) => state.playing
export const isFinished: TimelineSelector<boolean> = (state) => state.seconds >= state.duration
