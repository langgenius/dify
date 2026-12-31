import type { Target } from './script'
import { useRef } from 'react'
import { useSceneTarget } from '@/app/components/base/quick-guide/scene-context'
import { useTimelineWrite } from '@/app/components/base/timeline/use-timeline'
import { progress } from './script'

/** The cursor and the lens use the same anchors, even while zooming or scrolling. */
export function Anchor({
  name,
  x,
  y,
  click,
}: {
  name: Target
  x: number
  y: number
  click?: number
}) {
  const target = useSceneTarget(name)
  return (
    <span ref={target} className="absolute" style={{ left: x, top: y }}>
      {click !== undefined && <ClickRipple at={click} />}
    </span>
  )
}

function ClickRipple({ at }: { at: number }) {
  const ringRef = useRef<HTMLSpanElement>(null)
  useTimelineWrite(({ seconds }) => {
    if (!ringRef.current) return
    const p = progress(seconds - at + 0.08, 0.4)
    ringRef.current.style.opacity = String(p > 0 ? 1 - p : 0)
    ringRef.current.style.scale = String(p)
  })
  return (
    <span
      ref={ringRef}
      className="absolute -inset-s-4 -top-4 size-8 rounded-full border border-state-accent-solid bg-state-accent-solid/20"
    />
  )
}

/** Emphasize the current row without covering the original labels or values. */
export function Highlight({
  start,
  end = Infinity,
  x,
  y,
  width,
  height,
  radius,
}: {
  start: number
  end?: number
  x: number
  y: number
  width: number
  height: number
  radius?: number
}) {
  const ref = useRef<HTMLSpanElement>(null)
  useTimelineWrite(({ seconds }) => {
    if (ref.current)
      ref.current.style.opacity = String(
        progress(seconds - start, 0.2) * progress(end - seconds, 0.2),
      )
  })
  return (
    <span
      ref={ref}
      className="absolute rounded-md bg-state-accent-solid/5 opacity-0 ring-2 ring-state-accent-solid"
      style={{ left: x, top: y, width, height, borderRadius: radius }}
    />
  )
}
