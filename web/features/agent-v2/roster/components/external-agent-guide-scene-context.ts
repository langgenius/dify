import type { TimelineState } from '@/app/components/base/timeline/timeline'
import { createContext, use } from 'react'
import { useTimeline, useTimelineWrite } from '@/app/components/base/timeline/use-timeline'

/** `auto` plays unless the user prefers reduced motion; the others are the user's choice. */
export type ExternalAgentGuidePlayback = 'auto' | 'paused' | 'playing'

/** Every scene films a 16:9 browser viewport at real size; the camera supplies the close-ups. */
export const sceneStage = { width: 1280, height: 720 } as const

/** A point on the stage, as fractions of its width and height. */
export type Point = { x: number; y: number }

/** Lines up a target's edge with a fraction of the camera's view along one axis. */
export type SceneFocus<Target extends string> = {
  on: Target
  edge?: 'start' | 'center'
  at?: number
}

/** What the camera frames: its zoom, and the target it lines up on each axis, else the centre. */
export type SceneShot<Target extends string> = {
  zoom: number
  x?: SceneFocus<Target>
  y?: SceneFocus<Target>
}

/**
 * A scene as data. `beats` name every moment its view changes: parts read them through
 * `useSceneBeat`, and the camera and cursor redraw once each beat's view is laid out. `path`
 * moves the cursor from waypoint to waypoint; `shots` cut the camera from shot to shot.
 */
export type SceneScript<Beat extends string, Target extends string> = {
  duration: number
  beats: Readonly<Record<Beat, number>>
  path: readonly (readonly [seconds: number, target: Target | Point])[]
  shots: readonly (readonly [seconds: number, shot: SceneShot<Target>])[]
}

export type SceneContextValue = {
  script: SceneScript<string, string>
  targets: Map<string, HTMLElement>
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
  path: SceneScript<string, Target>['path'],
  seconds: number,
) {
  const next = path.findIndex(([at]) => at > seconds)
  const [fromAt, from] = path[next <= 0 ? path.length - 1 : next - 1]!
  const [toAt, to] = next <= 0 ? [fromAt, from] : path[next]!
  return { fromAt, from, toAt, to }
}

/** The time of the latest beat reached; a part compares it with its script's beats. */
export function useSceneBeat() {
  const { beats } = useScene().script
  return useTimeline(({ seconds }) =>
    Object.values(beats).reduce((latest, at) => (at <= seconds && at > latest ? at : latest), 0),
  )
}

/**
 * Writes a layout-dependent style every frame, and again after each beat's view commits: the tick
 * that crosses a beat runs before React lays the new view out.
 */
export function useSceneLayoutWrite(write: (state: TimelineState) => void) {
  useSceneBeat()
  useTimelineWrite(write)
}

/** Registers an element the cursor or camera can find by name. */
export function useSceneTarget(target: string) {
  const { targets } = useScene()
  return (element: HTMLElement | null) => {
    if (!element) return
    targets.set(target, element)
    return () => {
      if (targets.get(target) === element) targets.delete(target)
    }
  }
}

/** Whether the pointer rests on `target`: it has arrived and stays there. */
export function useSceneHovered(target: string) {
  const { path } = useScene().script
  return useTimeline(({ seconds }) => {
    const { from, to } = segmentAt(path, seconds)
    return from === target && to === target
  })
}
