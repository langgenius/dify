'use client'

import type { TourOutcome } from '../analytics'
import type { DemoEndState } from '../end-state'
import { Button } from '@langgenius/dify-ui/button'
import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'
import { useHotkey } from '@tanstack/react-hotkeys'
import { useEffect, useEffectEvent, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { createTimeline, isFinished, isPlaying } from '@/app/components/base/timeline/timeline'
import { TimelineContext, useTimeline } from '@/app/components/base/timeline/use-timeline'
import WorkflowPreview from '@/app/components/workflow/workflow-preview'
import { createDemoGraph } from '../demo-graph'
import { demoUsers } from '../demo-users'
import { DemoViewportFit } from '../demo-viewport'
import { demoDuration, demoMessages, visibleMessagesAt } from '../playback-script'
import { useMessageContent } from '../use-message-content'
import { DemoCanvasLayer } from './demo-canvas-layer'
import { DemoEndPanel } from './demo-end-panel'

const focusOnMount = (element: HTMLElement | null) => element?.focus()

type DemoStageProps = {
  /** Whether the guide has handed over to playback. */
  playing: boolean
  endState: DemoEndState
  onOutcome: (outcome: TourOutcome) => void
  onExit: () => void
}

function DemoMessageLog() {
  const { t } = useTranslation(['collaborationDemo'])
  const messageContent = useMessageContent()
  const playing = useTimeline(isPlaying)
  const visibleMessages = useTimeline(({ seconds }) => visibleMessagesAt(seconds))

  return (
    <div
      role="log"
      aria-live={playing ? 'polite' : 'off'}
      aria-relevant="additions"
      className="sr-only"
    >
      {demoMessages.slice(0, visibleMessages).map((message) => (
        <p key={message.id}>
          {t(($) => $['playback.messageLine'], {
            author: demoUsers[message.author].name,
            message: messageContent(message),
          })}
        </p>
      ))}
    </div>
  )
}

/**
 * The demo canvas and its playback: what moves with the canvas renders inside React Flow, and
 * the controls, end panel and message log beside it. The clock lives outside React state, so only
 * the parts that show the time render as it advances; the canvas does not.
 */
export function DemoStage({ playing, endState, onOutcome, onExit }: DemoStageProps) {
  const { t } = useTranslation(['collaborationDemo'])
  const reducedMotion = useMediaQuery('(prefers-reduced-motion: reduce)', { noSsr: true })
  const [timeline] = useState(() => createTimeline(demoDuration))
  const timelinePlaying = useTimeline(isPlaying, timeline)
  const finished = useTimeline(isFinished, timeline)
  const [replays, setReplays] = useState(0)
  const [threadOpen, setThreadOpen] = useState(true)
  const [threadReopened, setThreadReopened] = useState(false)
  useEffect(() => {
    if (!playing) return
    timeline.play()
    return timeline.pause
  }, [playing, timeline])

  useHotkey('Escape', timeline.pause, { enabled: timelinePlaying })

  const onFinished = useEffectEvent(() => onOutcome({ action: 'tour_completed' }))
  useEffect(() => {
    if (finished) onFinished()
  }, [finished])

  const changeThreadOpen = (open: boolean, fromMarker: boolean) => {
    if (!open) timeline.pause()
    setThreadReopened(fromMarker)
    setThreadOpen(open)
  }
  const resume = () => {
    setThreadReopened(false)
    setThreadOpen(true)
    timeline.play()
  }

  return (
    <TimelineContext value={timeline}>
      <WorkflowPreview
        {...createDemoGraph({
          start: t(($) => $['nodes.start']),
          checkOrder: t(($) => $['nodes.checkOrder']),
          lookupRefund: t(($) => $['nodes.lookupRefund']),
          generateReply: t(($) => $['nodes.generateReply']),
          refundStatus: t(($) => $['nodes.refundStatus']),
          askOrder: t(($) => $['nodes.askOrder']),
        })}
        miniMapToRight
      >
        <DemoViewportFit key={replays} />
        {playing && (
          <DemoCanvasLayer
            reducedMotion={reducedMotion}
            threadOpen={threadOpen}
            onThreadOpenChange={changeThreadOpen}
            focusThread={threadReopened}
          />
        )}
      </WorkflowPreview>
      {playing && (
        <>
          <DemoMessageLog />
          {finished ? (
            <DemoEndPanel
              state={endState}
              onExit={onExit}
              onReplay={() => {
                setThreadOpen(true)
                setThreadReopened(false)
                setReplays((count) => count + 1)
                timeline.restart()
              }}
            />
          ) : (
            <div
              data-role="demo-controls"
              className="pointer-events-auto absolute inset-x-0 bottom-4 z-20 mx-auto flex w-fit items-center gap-1 rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg p-1 shadow-lg"
            >
              <Button
                ref={focusOnMount}
                variant="ghost"
                onClick={timelinePlaying ? timeline.pause : resume}
              >
                <span
                  aria-hidden
                  className={timelinePlaying ? 'i-ri-pause-line size-4' : 'i-ri-play-line size-4'}
                />
                {timelinePlaying ? t(($) => $['playback.pause']) : t(($) => $['playback.resume'])}
              </Button>
              <Button
                variant="ghost"
                onClick={() => {
                  onOutcome({ action: 'tour_skipped', step: 'playback' })
                  timeline.skip()
                }}
              >
                {t(($) => $['playback.skip'])}
              </Button>
            </div>
          )}
        </>
      )}
    </TimelineContext>
  )
}
