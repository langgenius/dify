import type { TimelineState } from '@/app/components/base/timeline/timeline'
import { createContext, use, useEffect, useEffectEvent } from 'react'
import {
  TimelineContext,
  useTimeline,
  useTimelineWrite,
} from '@/app/components/base/timeline/use-timeline'

/** `auto` plays unless the user prefers reduced motion; the others are the user's choice. */
export type ExternalAgentGuidePlayback = 'auto' | 'paused' | 'playing'

export type Point = { x: number; y: number }

/** A cursor waypoint: at `seconds` the pointer reaches a registered target or a stage point. */
type SceneWaypoint<Target extends string> = readonly [seconds: number, target: Target | Point]

export type SceneScript<Target extends string> = {
  stage: { width: number; height: number }
  duration: number
  path: readonly SceneWaypoint<Target>[]
}

export type SceneContextValue = {
  script: SceneScript<string>
  targets: Map<string, HTMLElement>
  /** Called when the frame's size changes, so layout-dependent writes run again. */
  layoutListeners: Set<() => void>
}

export const SceneContext = createContext<SceneContextValue | null>(null)

export function useScene() {
  const scene = use(SceneContext)
  if (!scene) throw new Error('Guide scene parts must render inside ExternalAgentGuideSceneFrame.')
  return scene
}

/** The focus ring an autofocused field shows; an inert replay cannot take focus to draw it. */
export const sceneFocusRingClassName = 'bg-components-input-bg-active outline-2 outline-solid'

/** The hover look of a button the cursor rests on, per dify-ui Button variant. */
export const sceneHoverClassName = {
  primary: 'bg-components-button-primary-bg-hover shadow-xs shadow-shadow-shadow-3',
  secondary: 'bg-components-button-secondary-bg-hover',
} as const

/**
 * The path segment the pointer travels at `seconds`: from the last waypoint reached to the next
 * one, or resting on the last waypoint once the path ends.
 */
export function segmentAt<Target extends string>(
  path: readonly SceneWaypoint<Target>[],
  seconds: number,
) {
  const next = path.findIndex(([at]) => at > seconds)
  const [fromAt, from] = path[next <= 0 ? path.length - 1 : next - 1]!
  const [toAt, to] = next <= 0 ? [fromAt, from] : path[next]!
  return { fromAt, from, toAt, to }
}

export const within =
  (from: number, to = Number.POSITIVE_INFINITY) =>
  (state: { seconds: number }) =>
    state.seconds >= from && state.seconds < to

/** Registers an element as a cursor target and returns its ref callback. */
export function useSceneTarget(target: string) {
  const scene = useScene()
  return (element: HTMLElement | null) => {
    if (element) scene.targets.set(target, element)
    else scene.targets.delete(target)
  }
}

/**
 * Runs a write that measures layout on every tick and render, and again whenever the frame's
 * size changes: a paused or reduced-motion scene has no ticks to catch up once it is laid out.
 */
export function useSceneWrite(write: (state: TimelineState) => void) {
  const { layoutListeners } = useScene()
  const timeline = use(TimelineContext)
  const onLayout = useEffectEvent(() => {
    if (timeline) write(timeline.getState())
  })

  useTimelineWrite(write)
  useEffect(() => {
    const listener = () => onLayout()
    layoutListeners.add(listener)
    return () => {
      layoutListeners.delete(listener)
    }
  }, [layoutListeners])
}

/** Whether the pointer rests on `target`: it has arrived and stays there. */
export function useSceneHovered(target: string) {
  const { path } = useScene().script
  return useTimeline(({ seconds }) => {
    const { from, to } = segmentAt(path, seconds)
    return from === target && to === target
  })
}
