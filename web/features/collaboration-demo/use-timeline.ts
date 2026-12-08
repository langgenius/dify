import type { Timeline, TimelineSelector, TimelineState, TimelineValue } from './timeline'
import { createContext, use, useEffectEvent, useLayoutEffect, useSyncExternalStore } from 'react'

export const TimelineContext = createContext<Timeline | null>(null)

export function useTimelineApi(own?: Timeline) {
  const timeline = own ?? use(TimelineContext)
  if (!timeline) throw new Error('useTimelineApi must be used inside a TimelineContext provider.')
  return timeline
}

/** Renders again only when the selected value changes. Pass `timeline` where it is created. */
export function useTimeline<T extends TimelineValue>(
  select: TimelineSelector<T>,
  own?: Timeline,
): T {
  const timeline = useTimelineApi(own)
  const getSelection = () => select(timeline.getState())
  return useSyncExternalStore(timeline.subscribe, getSelection, getSelection)
}

/**
 * Runs `write` on every tick and after every render, without rendering on ticks. For values that
 * change each frame, such as positions written straight to an element's style.
 */
export function useTimelineWrite(write: (state: TimelineState) => void) {
  const timeline = useTimelineApi()
  const onTick = useEffectEvent(() => write(timeline.getState()))

  useLayoutEffect(() => {
    onTick()
  })
  useLayoutEffect(() => timeline.subscribe(() => onTick()), [timeline])
}
