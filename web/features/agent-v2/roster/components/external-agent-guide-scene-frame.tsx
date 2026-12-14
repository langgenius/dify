'use client'

import type { ReactNode, RefObject } from 'react'
import type {
  ExternalAgentGuidePlayback,
  Point,
  SceneContextValue,
  SceneScript,
} from './external-agent-guide-scene-context'
import type { Timeline, TimelineState } from '@/app/components/base/timeline/timeline'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'
import { use, useEffect, useEffectEvent, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { createTimeline, isPlaying } from '@/app/components/base/timeline/timeline'
import {
  TimelineContext,
  useTimeline,
  useTimelineWrite,
} from '@/app/components/base/timeline/use-timeline'
import { SceneContext, segmentAt, useScene } from './external-agent-guide-scene-context'

const easeOut = (p: number) => 1 - (1 - p) ** 4

/** What every guide scene takes from the dialog: the session's playback choice. */
export type ExternalAgentGuideSceneProps = {
  playback: ExternalAgentGuidePlayback
  onPlaybackChange: (playback: ExternalAgentGuidePlayback) => void
}

type ExternalAgentGuideSceneFrameProps<Target extends string> = ExternalAgentGuideSceneProps & {
  script: SceneScript<Target>
  children: ReactNode
}

/** Plays only while the frame is visible and the viewer has not paused or asked for less motion. */
function applyPlayback(
  timeline: Timeline,
  visible: boolean,
  playback: ExternalAgentGuidePlayback,
  reducedMotion: boolean,
) {
  if (visible && (playback === 'playing' || (playback === 'auto' && !reducedMotion)))
    timeline.play()
  else if (playback === 'auto' && reducedMotion) timeline.skip()
  else timeline.pause()
}

/**
 * The frame every guide step shares: a real-size stage scaled to the frame's width, a looping
 * timeline that holds the last beat before replaying, a pause control whose choice lasts for the
 * guide session, and the final frame under reduced motion. The stage is decorative; the step's
 * text carries the same instructions.
 */
export function ExternalAgentGuideSceneFrame<Target extends string>({
  script,
  playback,
  onPlaybackChange,
  children,
}: ExternalAgentGuideSceneFrameProps<Target>) {
  const [timeline] = useState(() => {
    const created = createTimeline(script.duration, { loop: true })
    if (playback === 'paused') created.skip()
    return created
  })
  const [scene] = useState<SceneContextValue>(() => ({ script, targets: new Map() }))
  const reducedMotion = useMediaQuery('(prefers-reduced-motion: reduce)', {})
  const frameRef = useRef<HTMLDivElement>(null)
  const stageRef = useRef<HTMLDivElement>(null)
  const visibleRef = useRef(false)

  const onResize = useEffectEvent(() =>
    applyPlayback(timeline, visibleRef.current, playback, reducedMotion),
  )

  useEffect(() => {
    const frame = frameRef.current
    const stage = stageRef.current
    if (!frame || !stage) return
    const observer = new ResizeObserver(([entry]) => {
      const width = entry?.contentRect.width ?? 0
      stage.style.scale = String(width / script.stage.width)
      visibleRef.current = width > 0
      onResize()
    })
    observer.observe(frame)
    return () => {
      observer.disconnect()
      timeline.pause()
    }
  }, [timeline, script.stage.width])

  useEffect(() => {
    applyPlayback(timeline, visibleRef.current, playback, reducedMotion)
  }, [timeline, playback, reducedMotion])

  return (
    <TimelineContext value={timeline}>
      <SceneContext value={scene}>
        <div className="relative @max-[480px]:hidden">
          <div
            ref={frameRef}
            aria-hidden
            inert
            style={{ aspectRatio: `${script.stage.width} / ${script.stage.height}` }}
            className="relative w-full overflow-hidden rounded-xl border-[0.5px] border-divider-subtle select-none"
          >
            <div
              ref={stageRef}
              style={{ width: script.stage.width, height: script.stage.height }}
              className="absolute inset-s-0 top-0 origin-top-left rtl:origin-top-right"
            >
              {children}
              <SceneCursor frameRef={frameRef} stageRef={stageRef} reducedMotion={reducedMotion} />
              <LoopFade stageRef={stageRef} />
            </div>
          </div>
          <PlaybackControl onPlaybackChange={onPlaybackChange} />
        </div>
      </SceneContext>
    </TimelineContext>
  )
}

const loopFadeOut = 0.3
const loopFadeIn = 0.2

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
 * The local user's pointer, drawn as the system arrow at the stage's scale and moved by writing
 * `translate` each frame. A press changes nothing on the pointer; the target shows its hover state.
 */
function SceneCursor({
  frameRef,
  stageRef,
  reducedMotion,
}: {
  frameRef: RefObject<HTMLDivElement | null>
  stageRef: RefObject<HTMLDivElement | null>
  reducedMotion: boolean
}) {
  const { script, targets } = useScene()
  const timeline = use(TimelineContext)
  const ref = useRef<HTMLDivElement>(null)
  const lastPointsRef = useRef(new Map<string, Point>())

  function draw({ seconds }: TimelineState) {
    const cursor = ref.current
    const stage = stageRef.current
    if (!cursor || !stage) return
    const bounds = stage.getBoundingClientRect()
    if (!bounds.width) return
    const scale = bounds.width / script.stage.width
    const pointOf = (target: string | Point): Point => {
      if (typeof target !== 'string')
        return { x: script.stage.width * target.x, y: script.stage.height * target.y }
      const rect = targets.get(target)?.getBoundingClientRect()
      if (!rect)
        return (
          lastPointsRef.current.get(target) ?? {
            x: script.stage.width / 2,
            y: script.stage.height / 2,
          }
        )
      const point = {
        x: (rect.left - bounds.left + Math.min(rect.width * 0.5, 40)) / scale,
        y: (rect.top - bounds.top + rect.height * 0.55) / scale,
      }
      lastPointsRef.current.set(target, point)
      return point
    }
    const { fromAt, from, toAt, to } = segmentAt(script.path, seconds)
    const linear = reducedMotion || toAt === fromAt ? 1 : (seconds - fromAt) / (toAt - fromAt)
    const progress = easeOut(linear)
    const start = pointOf(from)
    const end = pointOf(to)
    const arc = Math.sin(Math.PI * progress) * Math.hypot(end.x - start.x, end.y - start.y) * 0.06
    const x = start.x + (end.x - start.x) * progress
    const y = start.y + (end.y - start.y) * progress - arc
    cursor.style.translate = `${x}px ${y}px`
  }
  const onResize = useEffectEvent(() => {
    if (timeline) draw(timeline.getState())
  })

  useTimelineWrite(draw)
  useEffect(() => {
    const frame = frameRef.current
    if (!frame) return
    const observer = new ResizeObserver(() => onResize())
    observer.observe(frame)
    return () => observer.disconnect()
  }, [frameRef])

  return (
    <div ref={ref} className="pointer-events-none absolute z-20" style={{ left: 0, top: 0 }}>
      <svg
        viewBox="-3 -3 20 26"
        width="20"
        height="26"
        overflow="visible"
        style={{ left: -3, top: -3 }}
        className="absolute drop-shadow-[0_1px_1.5px_rgb(0_0_0/0.4)]"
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
