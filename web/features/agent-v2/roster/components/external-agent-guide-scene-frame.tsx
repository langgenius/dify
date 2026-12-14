'use client'

import type { ReactNode, RefObject } from 'react'
import type {
  ExternalAgentGuidePlayback,
  Point,
  SceneContextValue,
  SceneScript,
  SceneShot,
} from './external-agent-guide-scene-context'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { createTimeline, isPlaying } from '@/app/components/base/timeline/timeline'
import {
  TimelineContext,
  useTimeline,
  useTimelineWrite,
} from '@/app/components/base/timeline/use-timeline'
import {
  SceneContext,
  sceneStage,
  segmentAt,
  useScene,
  useSceneLayoutWrite,
} from './external-agent-guide-scene-context'

const easeOut = (p: number) => 1 - (1 - p) ** 4
const easeInOut = (p: number) => (p < 0.5 ? 2 * p * p : 1 - (-2 * p + 2) ** 2 / 2)
const loopFadeOut = 0.3
const loopFadeIn = 0.2
const cutSeconds = 0.6
/** The pointer's on-screen size relative to its 20×26 drawing, whatever the stage's scale. */
const cursorScreenScale = 0.75

/** What every guide scene takes from the dialog: the session's playback choice. */
export type ExternalAgentGuideSceneProps = {
  playback: ExternalAgentGuidePlayback
  onPlaybackChange: (playback: ExternalAgentGuidePlayback) => void
}

type ExternalAgentGuideSceneFrameProps<
  Beat extends string,
  Target extends string,
> = ExternalAgentGuideSceneProps & {
  script: SceneScript<Beat, Target>
  children: ReactNode
}

/**
 * The frame every guide step shares. It films the scene's stage through one camera, moves one
 * cursor, loops the timeline with a fade, and owns playback: it plays only while the frame has a
 * size, holds the final frame under reduced motion or a pause, and keeps a pause control in view.
 * The stage is decorative; the step's text carries the same instructions.
 */
export function ExternalAgentGuideSceneFrame<Beat extends string, Target extends string>({
  script,
  playback,
  onPlaybackChange,
  children,
}: ExternalAgentGuideSceneFrameProps<Beat, Target>) {
  const [timeline] = useState(() => {
    const created = createTimeline(script.duration, { loop: true })
    if (playback === 'paused') created.skip()
    return created
  })
  const [scene] = useState<SceneContextValue>(() => ({ script, targets: new Map() }))
  const reducedMotion = useMediaQuery('(prefers-reduced-motion: reduce)', {})
  const frameRef = useRef<HTMLDivElement>(null)
  const stageRef = useRef<HTMLDivElement>(null)
  const [scale, setScale] = useState(0)
  const visible = scale > 0

  useEffect(() => {
    const frame = frameRef.current
    if (!frame) return
    const observer = new ResizeObserver(([entry]) =>
      setScale((entry?.contentRect.width ?? 0) / sceneStage.width),
    )
    observer.observe(frame)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    if (!visible) return
    if (playback === 'playing' || (playback === 'auto' && !reducedMotion)) {
      const { seconds, duration } = timeline.getState()
      if (seconds >= duration) timeline.seek(duration - loopFadeOut)
      timeline.play()
    } else if (playback === 'auto') {
      timeline.skip()
    }
    return () => timeline.pause()
  }, [timeline, visible, playback, reducedMotion])

  return (
    <TimelineContext value={timeline}>
      <SceneContext value={scene}>
        <div className="relative @max-[480px]:hidden">
          <div
            ref={frameRef}
            aria-hidden
            inert
            style={{ aspectRatio: `${sceneStage.width} / ${sceneStage.height}` }}
            className="relative w-full overflow-hidden rounded-xl border-[0.5px] border-divider-subtle select-none"
          >
            {visible && (
              <div
                ref={stageRef}
                style={{ width: sceneStage.width, height: sceneStage.height, scale }}
                className="absolute inset-s-0 top-0 origin-top-left rtl:origin-top-right"
              >
                <SceneCamera>{children}</SceneCamera>
                <SceneCursor stageScale={scale} />
                <LoopFade stageRef={stageRef} />
              </div>
            )}
          </div>
          <PlaybackControl onPlaybackChange={onPlaybackChange} />
        </div>
      </SceneContext>
    </TimelineContext>
  )
}

type Box = { x: number; y: number; width: number; height: number }

/** Where a shot puts the camera: its targets lined up in the view, the view kept on the stage. */
function framing(shot: SceneShot<string>, boxOf: (target: string) => Box | undefined) {
  const origin = (axis: 'x' | 'y') => {
    const focus = shot[axis]
    const size = axis === 'x' ? sceneStage.width : sceneStage.height
    const view = size / shot.zoom
    const box = focus && boxOf(focus.on)
    const edge = !box
      ? size / 2
      : (axis === 'x' ? box.x : box.y) +
        (focus.edge === 'start' ? 0 : (axis === 'x' ? box.width : box.height) / 2)
    const start = edge - (box ? (focus.at ?? 0.5) : 0.5) * view
    return Math.min(Math.max(start, 0), size - view)
  }
  return { scale: shot.zoom, x: -shot.zoom * origin('x'), y: -shot.zoom * origin('y') }
}

/** Films the stage, easing from the previous shot to the one in force and measuring targets live. */
function SceneCamera({ children }: { children: ReactNode }) {
  const { script, targets } = useScene()
  const ref = useRef<HTMLDivElement>(null)

  useSceneLayoutWrite(({ seconds }) => {
    const camera = ref.current
    if (!camera) return
    const bounds = camera.getBoundingClientRect()
    if (!bounds.width) return
    const k = bounds.width / camera.offsetWidth
    const boxOf = (target: string) => {
      const rect = targets.get(target)?.getBoundingClientRect()
      return (
        rect && {
          x: (rect.left - bounds.left) / k,
          y: (rect.top - bounds.top) / k,
          width: rect.width / k,
          height: rect.height / k,
        }
      )
    }
    let index = 0
    script.shots.forEach(([at], i) => {
      if (at <= seconds) index = i
    })
    const [at, shot] = script.shots[index]!
    const to = framing(shot, boxOf)
    const from = framing(script.shots[Math.max(0, index - 1)]![1], boxOf)
    const p = index === 0 ? 1 : easeInOut(Math.min(1, (seconds - at) / cutSeconds))
    const mix = (a: number, b: number) => a + (b - a) * p
    camera.style.scale = String(mix(from.scale, to.scale))
    camera.style.translate = `${mix(from.x, to.x)}px ${mix(from.y, to.y)}px`
  })

  return (
    <div ref={ref} className="absolute inset-0 origin-top-left">
      {children}
    </div>
  )
}

/** Fades the stage out at the end of a loop and in at its start, so the replay never jumps. */
function LoopFade({ stageRef }: { stageRef: RefObject<HTMLDivElement | null> }) {
  useTimelineWrite(({ seconds, duration, playing }) => {
    const stage = stageRef.current
    if (!stage) return
    const opacity = String(
      !playing
        ? 1
        : Math.min(1, seconds / loopFadeIn, Math.max(0, (duration - seconds) / loopFadeOut)),
    )
    if (stage.style.opacity !== opacity) stage.style.opacity = opacity
  })
  return null
}

function PlaybackControl({
  onPlaybackChange,
}: {
  onPlaybackChange: (playback: ExternalAgentGuidePlayback) => void
}) {
  const { t } = useTranslation(['agentRoster'])
  const playing = useTimeline(isPlaying)
  const label = playing
    ? t(($) => $['external.guide.demo.pause'])
    : t(($) => $['external.guide.demo.play'])

  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <IconButton
            aria-label={label}
            size="lg"
            variant="secondary"
            className="absolute inset-s-2 bottom-2"
            onClick={() => onPlaybackChange(playing ? 'paused' : 'playing')}
          >
            <span
              aria-hidden
              className={cn('size-4', playing ? 'i-ri-pause-line' : 'i-ri-play-line')}
            />
          </IconButton>
        }
      />
      <TooltipContent>{label}</TooltipContent>
    </Tooltip>
  )
}

/**
 * The local user's pointer, drawn as the system arrow at a constant on-screen size above the
 * camera and moved by writing `translate`. A press changes nothing on the pointer; the target
 * shows its hover state. A target that unmounts mid-path keeps its last measured position.
 */
function SceneCursor({ stageScale }: { stageScale: number }) {
  const { script, targets } = useScene()
  const ref = useRef<HTMLDivElement>(null)
  const lastPointsRef = useRef(new Map<string, Point>())

  useSceneLayoutWrite(({ seconds }) => {
    const cursor = ref.current
    const stage = cursor?.parentElement
    if (!cursor || !stage) return
    const bounds = stage.getBoundingClientRect()
    if (!bounds.width) return
    const scale = bounds.width / sceneStage.width
    const pointOf = (target: string | Point): Point => {
      if (typeof target !== 'string')
        return { x: sceneStage.width * target.x, y: sceneStage.height * target.y }
      const rect = targets.get(target)?.getBoundingClientRect()
      if (!rect)
        return (
          lastPointsRef.current.get(target) ?? {
            x: sceneStage.width / 2,
            y: sceneStage.height / 2,
          }
        )
      const point = {
        x: (rect.left - bounds.left + Math.min(rect.width * 0.5, 30)) / scale,
        y: (rect.top - bounds.top + rect.height * 0.55) / scale,
      }
      lastPointsRef.current.set(target, point)
      return point
    }
    const { fromAt, from, toAt, to } = segmentAt(script.path, seconds)
    const progress = easeOut(toAt === fromAt ? 1 : (seconds - fromAt) / (toAt - fromAt))
    const start = pointOf(from)
    const end = pointOf(to)
    const arc = Math.sin(Math.PI * progress) * Math.hypot(end.x - start.x, end.y - start.y) * 0.06
    const x = start.x + (end.x - start.x) * progress
    const y = start.y + (end.y - start.y) * progress - arc
    cursor.style.translate = `${x}px ${y}px`
  })

  return (
    <div ref={ref} className="pointer-events-none absolute z-20" style={{ left: 0, top: 0 }}>
      <svg
        viewBox="-3 -3 20 26"
        width="20"
        height="26"
        overflow="visible"
        style={{ left: -3, top: -3, scale: cursorScreenScale / stageScale }}
        className="absolute origin-[3px_3px] drop-shadow-[0_1px_1.5px_rgb(0_0_0/0.4)]"
      >
        <path
          d="M0 0V15.6L3.6 12.2L5.9 17.6L8.4 16.5L6.2 11.2H11.2Z"
          fill="#000"
          stroke="#fff"
          strokeWidth="3"
          strokeLinejoin="round"
          paintOrder="stroke fill"
        />
      </svg>
    </div>
  )
}
