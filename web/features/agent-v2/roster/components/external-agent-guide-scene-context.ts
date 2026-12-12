import { createContext, use } from 'react'
import { useTimeline } from '@/app/components/base/timeline/use-timeline'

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
}

export const SceneContext = createContext<SceneContextValue | null>(null)

export function useScene() {
  const scene = use(SceneContext)
  if (!scene) throw new Error('Guide scene parts must render inside ExternalAgentGuideSceneFrame.')
  return scene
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

/** Whether the pointer rests on `target`: it has arrived and stays there. */
export function useSceneHovered(target: string) {
  const { path } = useScene().script
  return useTimeline(({ seconds }) => {
    let index = -1
    path.forEach(([at], i) => {
      if (at <= seconds) index = i
    })
    const [, current] = path[index] ?? []
    const next = path[index + 1]
    return current === target && (next === undefined || next[1] === target)
  })
}
