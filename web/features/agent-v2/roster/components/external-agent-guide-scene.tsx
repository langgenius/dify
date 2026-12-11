'use client'

import type { ReactNode, RefObject } from 'react'
import type { Timeline } from '@/app/components/base/timeline/timeline'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Infotip, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { Input } from '@langgenius/dify-ui/input'
import { SegmentedControl, SegmentedControlItem } from '@langgenius/dify-ui/segmented-control'
import {
  Select,
  SelectIcon,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { Textarea } from '@langgenius/dify-ui/textarea'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'
import { createContext, use, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import { createTimeline, isPlaying } from '@/app/components/base/timeline/timeline'
import {
  TimelineContext,
  useTimeline,
  useTimelineWrite,
} from '@/app/components/base/timeline/use-timeline'
import BlockIcon from '@/app/components/workflow/block-icon'
import { BlockEnum } from '@/app/components/workflow/types'
import { ExternalConnectionSteps } from './external-connection-steps'

const stage = { width: 709, height: 399 }
const sampleAgent = {
  name: 'B2B Lead Scoring Agent',
  request:
    'Lead: Sarah Chen, VP of Engineering at Acme FinTech (450 employees). Budget: $45,000/year. Looking to roll out an enterprise platform into production this quarter with SSO and SOC 2 compliance.',
}
const agentIconFallback = {
  content: '🔗',
  background: 'var(--color-components-icon-bg-midnight-soft)',
}

type Point = { x: number; y: number }
type Waypoint = readonly [seconds: number, target: string | Point]

const StageContext = createContext<{
  stageRef: RefObject<HTMLDivElement | null>
  reducedMotion: boolean
} | null>(null)

const easeInOut = (p: number) => (p < 0.5 ? 4 * p * p * p : 1 - (-2 * p + 2) ** 3 / 2)
const within =
  (from: number, to = Number.POSITIVE_INFINITY) =>
  (state: { seconds: number }) =>
    state.seconds >= from && state.seconds < to

/**
 * The frame every guide step shares: a real-size stage scaled into a 16:9 frame, a loop that
 * holds the last beat before replaying, a pause control, and the final frame under reduced motion.
 */
function GuideScene({ duration, children }: { duration: number; children: ReactNode }) {
  const [timeline] = useState(() => createTimeline(duration))
  const reducedMotion = useMediaQuery('(prefers-reduced-motion: reduce)', {})
  const stageRef = useRef<HTMLDivElement>(null)
  const pausedRef = useRef(false)
  const stageContext = useMemo(() => ({ stageRef, reducedMotion }), [reducedMotion])

  useEffect(() => {
    if (reducedMotion) {
      timeline.skip()
      return
    }
    timeline.play()
    const stop = timeline.subscribe(() => {
      const state = timeline.getState()
      if (state.seconds >= state.duration && !pausedRef.current)
        queueMicrotask(() => timeline.restart())
    })
    return () => {
      stop()
      timeline.pause()
    }
  }, [timeline, reducedMotion])

  return (
    <TimelineContext value={timeline}>
      <StageContext value={stageContext}>
        <div className="relative @max-[520px]:hidden">
          <div
            aria-hidden
            inert
            className="relative aspect-video w-full overflow-hidden rounded-xl border-[0.5px] border-divider-subtle bg-background-body select-none"
          >
            <div
              ref={stageRef}
              style={{ width: stage.width, height: stage.height }}
              className="absolute inset-s-0 top-0 origin-top-left scale-75 rtl:origin-top-right"
            >
              {children}
            </div>
          </div>
          <PlaybackControl timeline={timeline} pausedRef={pausedRef} />
        </div>
      </StageContext>
    </TimelineContext>
  )
}

function PlaybackControl({
  timeline,
  pausedRef,
}: {
  timeline: Timeline
  pausedRef: RefObject<boolean>
}) {
  const { t } = useTranslation(['common'])
  const playing = useTimeline(isPlaying)
  const label = playing
    ? t(($) => $['operation.pause'], { ns: 'common' })
    : t(($) => $['operation.play'], { ns: 'common' })

  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <IconButton
            aria-label={label}
            size="lg"
            variant="secondary"
            className="absolute inset-e-2 bottom-2"
            onClick={() => {
              pausedRef.current = playing
              const state = timeline.getState()
              if (playing) timeline.pause()
              else if (state.seconds >= state.duration) timeline.restart()
              else timeline.play()
            }}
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

/** One beat of a scene, faded in and out over its interval. */
function Beat({
  from,
  to,
  className,
  children,
}: {
  from: number
  to?: number
  className?: string
  children: ReactNode
}) {
  const visible = useTimeline(within(from, to))
  return (
    <div
      className={cn(
        'absolute inset-0 transition-opacity duration-300 motion-reduce:transition-none',
        visible ? 'opacity-100' : 'opacity-0',
        className,
      )}
    >
      {children}
    </div>
  )
}

/** A pointer that travels between targets, measured on every frame so it follows real layout. */
function StageCursor({
  path,
  clicks,
  targets,
}: {
  path: readonly Waypoint[]
  clicks: readonly number[]
  targets: Record<string, RefObject<HTMLElement | null>>
}) {
  const scene = use(StageContext)
  const ref = useRef<HTMLSpanElement>(null)
  const pressed = useTimeline(({ seconds }) =>
    clicks.some((at) => seconds >= at && seconds < at + 0.18),
  )

  useTimelineWrite(({ seconds }) => {
    const cursor = ref.current
    const stageElement = scene?.stageRef.current
    if (!cursor || !stageElement) return
    const bounds = stageElement.getBoundingClientRect()
    const scale = bounds.width / stage.width
    const rtl = getComputedStyle(stageElement).direction === 'rtl'
    const pointOf = (target: string | Point): Point => {
      if (typeof target !== 'string')
        return { x: stage.width * target.x, y: stage.height * target.y }
      const rect = targets[target]?.current?.getBoundingClientRect()
      if (!rect) return { x: stage.width / 2, y: stage.height / 2 }
      const fromStart = rtl ? bounds.right - rect.right : rect.left - bounds.left
      return {
        x: (fromStart + Math.min(rect.width * 0.55, 48)) / scale,
        y: (rect.top - bounds.top + rect.height * 0.6) / scale,
      }
    }
    const next = path.findIndex(([at]) => at > seconds)
    const [fromAt, from] = path[next <= 0 ? path.length - 1 : next - 1]!
    const [toAt, to] = next <= 0 ? [fromAt, from] : path[next]!
    const progress =
      scene?.reducedMotion || toAt === fromAt ? 1 : easeInOut((seconds - fromAt) / (toAt - fromAt))
    const start = pointOf(from)
    const end = pointOf(to)
    const x = start.x + (end.x - start.x) * progress
    cursor.style.translate = `${rtl ? -x : x}px ${start.y + (end.y - start.y) * progress}px`
  })

  return (
    <span ref={ref} className="pointer-events-none absolute inset-s-0 top-0 z-10">
      <span
        className={cn(
          'absolute -inset-s-3 -top-3 size-6 rounded-full bg-state-accent-solid/25 transition-[scale,opacity] duration-200 motion-reduce:transition-none',
          pressed ? 'scale-100 opacity-100' : 'scale-50 opacity-0',
        )}
      />
      <svg viewBox="0 0 16 20" className="relative h-5 w-4 drop-shadow-xs rtl:-scale-x-100">
        <path
          d="M1 1v15.2l3.9-3.7 2.6 6 2.6-1.1-2.6-5.9H13L1 1Z"
          fill="#101828"
          stroke="#fff"
          strokeWidth="1.2"
          strokeLinejoin="round"
        />
      </svg>
    </span>
  )
}

const focusBeatClassName = 'flex items-center justify-center bg-background-default-subtle'
const panelClassName =
  'flex flex-col rounded-2xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-xl'

export function ExternalAgentGuideConnectScene({ endpoint }: { endpoint: string }) {
  return (
    <GuideScene duration={5.4}>
      <ConnectScene endpoint={endpoint} />
    </GuideScene>
  )
}

function ConnectScene({ endpoint }: { endpoint: string }) {
  const { t } = useTranslation(['agentRoster', 'common'])
  const connectRef = useRef<HTMLButtonElement>(null)
  const endpointRef = useRef<HTMLInputElement>(null)
  const verifyRef = useRef<HTMLButtonElement>(null)
  const typed = useTimeline(({ seconds }) =>
    Math.round(endpoint.length * Math.min(1, Math.max(0, (seconds - 1.75) / 0.9))),
  )
  const verifying = useTimeline(within(3.2, 3.9))
  const statusOptions = [
    { value: 'all', label: t(($) => $['roster.filters.all']) },
    { value: 'enabled', label: t(($) => $['external.filters.enabled']) },
    { value: 'disabled', label: t(($) => $['external.filters.disabled']) },
  ]

  return (
    <>
      <Beat from={0} to={1.4} className="bg-background-body">
        <div className="flex items-center gap-2 px-6 pt-10 pb-3">
          <SegmentedControl value="all" className="shrink-0">
            {statusOptions.map((option) => (
              <SegmentedControlItem key={option.value} value={option.value}>
                {option.label}
              </SegmentedControlItem>
            ))}
          </SegmentedControl>
          <div className="flex h-8 w-50 items-center gap-1 rounded-lg bg-components-input-bg-normal px-2 system-sm-regular text-components-input-text-placeholder">
            <span aria-hidden className="i-ri-search-line size-4" />
            {t(($) => $['external.searchPlaceholder'])}
          </div>
          <Button ref={connectRef} variant="primary" className="ms-auto">
            <span aria-hidden className="i-ri-add-line size-4" />
            {t(($) => $['external.connect'])}
          </Button>
        </div>
        <div className="grid grid-cols-2 gap-3 px-6 pt-1">
          {[0, 1, 2, 3].map((card) => (
            <div key={card} className="h-43 rounded-xl bg-background-default-lighter" />
          ))}
        </div>
      </Beat>
      <Beat from={1.4} to={3.9} className={focusBeatClassName}>
        <div className={cn(panelClassName, 'w-150')}>
          <div className="flex flex-col gap-1 px-6 pt-6 pb-3">
            <p className="title-2xl-semi-bold text-text-primary">
              {t(($) => $['external.connect'])}
            </p>
            <p className="system-xs-regular text-text-tertiary">
              {t(($) => $['external.connection.description'])}
            </p>
          </div>
          <div className="flex flex-col gap-4 px-6 py-3">
            <ExternalConnectionSteps step="connection" />
            <Field className="flex flex-col gap-1.5">
              <div className="flex items-center gap-0.5">
                <FieldLabel>{t(($) => $['external.connection.endpoint'])}</FieldLabel>
                <Infotip>
                  <InfotipTrigger aria-label={t(($) => $['external.connection.endpoint'])} />
                </Infotip>
              </div>
              <Input
                ref={endpointRef}
                readOnly
                value={endpoint.slice(0, typed)}
                placeholder="https://"
              />
            </Field>
            <Field className="flex flex-col gap-1.5">
              <Select
                items={[{ value: 'none', label: t(($) => $['external.connection.none']) }]}
                value="none"
              >
                <div className="flex flex-col gap-1">
                  <SelectLabel>{t(($) => $['external.connection.authentication'])}</SelectLabel>
                  <SelectTrigger>
                    <SelectValue />
                    <SelectIcon />
                  </SelectTrigger>
                </div>
              </Select>
            </Field>
          </div>
          <div className="flex items-center justify-end gap-2 px-6 pt-5 pb-6">
            <Button variant="secondary">{t(($) => $['operation.cancel'], { ns: 'common' })}</Button>
            <Button ref={verifyRef} variant="primary" loading={verifying}>
              {verifying
                ? t(($) => $['external.connection.verifying'])
                : t(($) => $['external.connection.verify'])}
            </Button>
          </div>
        </div>
      </Beat>
      <Beat from={3.9} className={focusBeatClassName}>
        <div className={cn(panelClassName, 'w-150 gap-4 px-6 py-6')}>
          <ExternalConnectionSteps step="details" />
          <div className="rounded-[10px] bg-background-section px-4 py-3.5">
            <div className="flex items-center gap-3">
              <AppIcon size="medium" shape="circle" fallback={agentIconFallback} />
              <div className="min-w-0 flex-1">
                <p className="system-sm-semibold text-text-primary">{sampleAgent.name}</p>
                <p className="system-xs-regular text-text-tertiary">A2A 1.0</p>
              </div>
              <Badge tone="success" size="md">
                {t(($) => $['external.connection.verified'])}
              </Badge>
            </div>
          </div>
        </div>
      </Beat>
      <StageCursor
        path={[
          [0, { x: 0.6, y: 0.72 }],
          [0.8, 'connect'],
          [1.3, 'connect'],
          [1.7, 'endpoint'],
          [2.7, 'endpoint'],
          [3, 'verify'],
          [3.9, 'verify'],
          [4.5, { x: 0.82, y: 0.86 }],
        ]}
        clicks={[0.95, 3.1]}
        targets={{ connect: connectRef, endpoint: endpointRef, verify: verifyRef }}
      />
    </>
  )
}

export function ExternalAgentGuideTestScene() {
  return (
    <GuideScene duration={4.8}>
      <TestScene />
    </GuideScene>
  )
}

function TestScene() {
  const { t } = useTranslation(['agentRoster'])
  const testRef = useRef<HTMLButtonElement>(null)
  const exampleRef = useRef<HTMLButtonElement>(null)
  const runRef = useRef<HTMLButtonElement>(null)
  const filled = useTimeline(within(2.15))

  return (
    <>
      <Beat from={0} to={1.4} className="bg-background-body">
        <div className="flex items-start gap-3 px-6 pt-10">
          <AppIcon size="xl" shape="circle" fallback={agentIconFallback} />
          <div className="flex min-w-0 flex-1 flex-col gap-1.5">
            <div className="flex items-center gap-2.5">
              <p className="truncate title-2xl-semi-bold font-bold text-text-primary">
                {sampleAgent.name}
              </p>
              <Badge tone="success" size="md">
                {t(($) => $['external.filters.enabled'])}
              </Badge>
            </div>
            <p className="system-sm-regular text-text-tertiary">
              {t(($) => $['external.overview.type'])}
            </p>
          </div>
        </div>
        <div className="flex justify-end gap-2 px-6 pt-4">
          <Button variant="secondary">
            {t(($) => $['external.overview.manage'])}
            <span aria-hidden className="i-ri-arrow-down-s-line size-4" />
          </Button>
          <Button ref={testRef} variant="secondary">
            <span aria-hidden className="i-ri-play-circle-line size-4" />
            {t(($) => $['external.overview.test'])}
          </Button>
          <Button variant="primary">
            <span aria-hidden className="i-ri-add-line size-4" />
            {t(($) => $['external.overview.createApp'])}
          </Button>
        </div>
        <div className="flex flex-col gap-2 px-6 pt-8">
          <p className="system-md-semibold text-text-primary">
            {t(($) => $['external.overview.about'])}
          </p>
          <div className="h-3 w-4/5 rounded-sm bg-background-default-lighter" />
          <div className="h-3 w-3/5 rounded-sm bg-background-default-lighter" />
        </div>
      </Beat>
      <Beat from={1.4} className={focusBeatClassName}>
        <div className={cn(panelClassName, 'w-100 gap-3 p-5')}>
          <div className="flex flex-col gap-0.5">
            <p className="system-xl-semibold text-text-primary">
              {t(($) => $['external.overview.test'])}
            </p>
            <p className="system-xs-regular text-text-tertiary">
              {t(($) => $['external.overview.testDescription'])}
            </p>
          </div>
          <Field className="flex flex-col gap-1.5">
            <FieldLabel>{t(($) => $['external.overview.testRequest'])}</FieldLabel>
            <Textarea
              key={filled ? 'filled' : 'empty'}
              readOnly
              className="h-24"
              defaultValue={filled ? sampleAgent.request : ''}
              placeholder={t(($) => $['external.overview.testRequestPlaceholder'])}
            />
          </Field>
          <div className="flex items-center gap-2 system-xs-regular text-text-tertiary">
            {t(($) => $['external.overview.examples'])}
            <Button ref={exampleRef} size="small" variant="secondary">
              Score &amp; Qualify B2B Lead
            </Button>
          </div>
          <Button ref={runRef} variant="primary" disabled={!filled} className="w-full">
            <span aria-hidden className="i-ri-play-line size-4" />
            {t(($) => $['external.overview.sendRequest'])}
          </Button>
        </div>
      </Beat>
      <StageCursor
        path={[
          [0, { x: 0.6, y: 0.7 }],
          [0.8, 'test'],
          [1.3, 'test'],
          [1.9, 'example'],
          [2.5, 'example'],
          [3.1, 'run'],
        ]}
        clicks={[0.95, 2.05]}
        targets={{ test: testRef, example: exampleRef, run: runRef }}
      />
    </>
  )
}

export function ExternalAgentGuideOrchestrateScene() {
  return (
    <GuideScene duration={4.4}>
      <OrchestrateScene />
    </GuideScene>
  )
}

function OrchestrateScene() {
  const { t } = useTranslation(['agentRoster', 'workflow', 'navigation'])
  const agentItemRef = useRef<HTMLDivElement>(null)
  const externalTabRef = useRef<HTMLSpanElement>(null)
  const agentRowRef = useRef<HTMLDivElement>(null)
  const selectorOpen = useTimeline(within(1))
  const externalTab = useTimeline(within(2))
  const chosen = useTimeline(within(2.8))
  const blocks = [
    { label: null, items: [BlockEnum.AgentV2, BlockEnum.LLM, BlockEnum.KnowledgeRetrieval] },
    { label: 'question-understand', items: [BlockEnum.QuestionClassifier] },
    { label: 'logic', items: [BlockEnum.IfElse] },
  ] as const

  return (
    <div
      className="absolute inset-0 bg-workflow-canvas-workflow-bg"
      style={{
        backgroundImage:
          'radial-gradient(var(--color-workflow-canvas-workflow-dot-color) 1.2px, transparent 1.2px)',
        backgroundSize: '14px 14px',
      }}
    >
      <div className="absolute inset-s-6 top-6 w-64 rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-lg">
        <div className="flex h-8 items-center gap-4 border-b border-divider-subtle px-3">
          <span className="system-sm-medium text-text-primary">
            {t(($) => $['tabs.blocks'], { ns: 'workflow' })}
          </span>
          <span className="system-sm-medium text-text-tertiary">
            {t(($) => $['tabs.tools'], { ns: 'workflow' })}
          </span>
        </div>
        <div className="m-2 flex h-8 items-center gap-1 rounded-lg bg-components-input-bg-normal px-2 system-sm-regular text-components-input-text-placeholder">
          <span aria-hidden className="i-ri-search-line size-4 shrink-0" />
          <span className="truncate">{t(($) => $['tabs.searchBlock'], { ns: 'workflow' })}</span>
        </div>
        <div className="p-1">
          {blocks.map((group) => (
            <div key={group.label ?? 'default'} className="mb-1 last-of-type:mb-0">
              {group.label && (
                <div className="flex h-5.5 items-start px-3 text-xs font-medium text-text-tertiary">
                  {t(($) => $[`tabs.${group.label}`], { ns: 'workflow' })}
                </div>
              )}
              {group.items.map((type) => (
                <div
                  key={type}
                  ref={type === BlockEnum.AgentV2 ? agentItemRef : undefined}
                  className={cn(
                    'flex h-8 items-center rounded-lg px-3',
                    type === BlockEnum.AgentV2 && selectorOpen && 'bg-state-base-hover',
                  )}
                >
                  <BlockIcon className="me-2 shrink-0" type={type} />
                  <span className="min-w-0 grow truncate text-sm text-text-secondary">
                    {t(($) => $[`blocks.${type}`], { ns: 'workflow' })}
                  </span>
                  {type === BlockEnum.AgentV2 && (
                    <span
                      aria-hidden
                      className="i-custom-vender-solid-general-arrow-down-round-fill size-4 shrink-0 -rotate-90 text-text-tertiary"
                    />
                  )}
                </div>
              ))}
            </div>
          ))}
        </div>
      </div>
      <div
        className={cn(
          'absolute inset-s-72 top-6 flex w-92 flex-col rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-lg transition-opacity duration-200 motion-reduce:transition-none',
          selectorOpen ? 'opacity-100' : 'opacity-0',
        )}
      >
        <div className="p-2">
          <div className="flex h-8 items-center gap-1 rounded-lg bg-components-input-bg-normal px-2 system-sm-regular text-components-input-text-placeholder">
            <span aria-hidden className="i-ri-search-line size-4 shrink-0" />
            {t(($) => $['roster.nodeSelector.searchPlaceholder'])}
          </div>
        </div>
        <div className="flex h-8 items-center gap-0.5 border-b border-divider-subtle px-3">
          {(['all', 'dify', 'external'] as const).map((tab) => (
            <span
              key={tab}
              ref={tab === 'external' ? externalTabRef : undefined}
              className={cn(
                'flex h-6 items-center gap-1 rounded-md px-2 py-1 system-xs-medium',
                tab === (externalTab ? 'external' : 'all')
                  ? 'bg-state-base-hover-alt text-text-primary'
                  : 'text-text-tertiary',
              )}
            >
              {t(($) => $[`roster.nodeSelector.tabs.${tab}`])}
              {tab === 'external' && (
                <Badge size="xs">{t(($) => $['menus.status'], { ns: 'navigation' })}</Badge>
              )}
            </span>
          ))}
        </div>
        <div className="flex min-h-26 flex-col p-1">
          {!externalTab && (
            <div className="flex min-h-8 items-center gap-2 rounded-lg py-1.5 ps-3 pe-2">
              <span className="size-8 shrink-0 rounded-lg bg-background-default-lighter" />
              <span className="h-3 w-28 rounded-sm bg-background-default-lighter" />
            </div>
          )}
          <div
            ref={agentRowRef}
            className={cn(
              'flex min-h-8 items-center gap-2 rounded-lg py-1.5 ps-3 pe-2',
              chosen && 'bg-state-base-hover',
            )}
          >
            <AppIcon size="small" shape="circle" fallback={agentIconFallback} />
            <span className="flex min-w-0 flex-1 items-center gap-2">
              <span className="truncate system-sm-medium text-text-secondary">
                {sampleAgent.name}
              </span>
              {!externalTab && (
                <span className="shrink-0 system-xs-regular text-text-quaternary">
                  {t(($) => $['roster.nodeSelector.source.external'])}
                </span>
              )}
            </span>
          </div>
        </div>
        <div className="border-t border-divider-subtle p-1">
          <div className="flex h-8 items-center gap-2 rounded-lg ps-3 pe-2 system-xs-medium text-text-secondary">
            <span aria-hidden className="i-ri-add-line size-4 shrink-0 text-text-tertiary" />
            {t(($) => $['roster.nodeSelector.startFromScratch'])}
          </div>
        </div>
        <div className="flex h-8 items-center border-t border-divider-subtle px-4 system-xs-medium text-text-tertiary">
          {t(($) => $['roster.nodeSelector.manageInAgentConsole'])}
          <span aria-hidden className="ms-0.5 i-ri-arrow-right-up-line size-3" />
        </div>
      </div>
      <StageCursor
        path={[
          [0, { x: 0.25, y: 0.9 }],
          [0.8, 'agent'],
          [1.4, 'agent'],
          [1.85, 'external'],
          [2.3, 'external'],
          [2.7, 'row'],
        ]}
        clicks={[2, 2.8]}
        targets={{ agent: agentItemRef, external: externalTabRef, row: agentRowRef }}
      />
    </div>
  )
}
