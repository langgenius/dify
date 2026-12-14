import type { Waypoint } from '@/app/components/base/timeline/path'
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
type SceneFocus<Target extends string> = {
  on: Target
  edge?: 'start' | 'center' | 'end'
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
  path: readonly Waypoint<Target | Point>[]
  shots: readonly Waypoint<SceneShot<Target>>[]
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

/**
 * The hover look of a target while the cursor is over it, which the frame marks with
 * `data-scene-hover`; per dify-ui Button variant, plus menu items and list rows.
 */
export const sceneHoverClassName = {
  primary:
    'data-scene-hover:bg-components-button-primary-bg-hover data-scene-hover:shadow-xs data-scene-hover:shadow-shadow-shadow-3 data-scene-hover:inset-ring-components-button-primary-border-hover',
  secondary:
    'data-scene-hover:bg-components-button-secondary-bg-hover data-scene-hover:inset-ring-components-button-secondary-border-hover',
  item: 'data-scene-hover:bg-state-base-hover',
  row: 'data-scene-hover:bg-components-button-ghost-bg-hover',
} as const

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

/** Registers an element the cursor, its hover and the camera can find by name. */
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
