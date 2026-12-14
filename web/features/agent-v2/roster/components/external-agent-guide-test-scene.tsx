'use client'

import type { ReactNode } from 'react'
import type { SceneScript } from './external-agent-guide-scene-context'
import type { ExternalAgentGuideSceneProps } from './external-agent-guide-scene-frame'
import type { ExternalAgentListItem } from './external-agent-list'
import type { TestAgentRun } from '@/features/agent-v2/external-agent/overview/test-run/use-test-run'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Kbd, KbdGroup } from '@langgenius/dify-ui/kbd'
import { Textarea } from '@langgenius/dify-ui/textarea'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { useTimeline } from '@/app/components/base/timeline/use-timeline'
import { ExternalAgentIdentity } from '@/features/agent-v2/external-agent/overview/identity'
import { TestAgentResults } from '@/features/agent-v2/external-agent/overview/test-run/results'
import { sampleAgent } from './external-agent-guide-sample'
import {
  sceneFocusRingClassName,
  sceneHoverClassName,
  useScene,
  useSceneHovered,
  useSceneTarget,
  useSceneWrite,
  within,
} from './external-agent-guide-scene-context'
import { ExternalAgentGuideSceneFrame } from './external-agent-guide-scene-frame'

const drawerOpensAt = 1
const zoomFrom = 1.4
const filledAt = 2.7
const toRunFrom = 3
const runFrom = 4.05
const succeededFrom = 5.15
/** The pan to the result waits a beat, so the switch to success reads before the camera moves. */
const toResultsFrom = 5.5
const cutSeconds = 0.6
/** A 16:9 browser viewport at real size; the camera supplies the close-ups. */
const stage = { width: 1280, height: 720 }
const zoom = 2.2
const script: SceneScript<'test' | 'example' | 'run'> = {
  stage,
  duration: 7.8,
  path: [
    [0, { x: 0.5, y: 0.72 }],
    [0.75, 'test'],
    [drawerOpensAt, 'test'],
    [1.7, { x: 0.08, y: 0.55 }],
    [2.5, 'example'],
    [filledAt, 'example'],
    [3.8, 'run'],
    [runFrom, 'run'],
    [4.6, { x: 0.07, y: 0.7 }],
  ],
}

const sampleListItem: ExternalAgentListItem = {
  key: 'sample',
  name: sampleAgent.name,
  role: '',
  description: sampleAgent.description,
  enabled: true,
  connectedByMe: true,
  createdAt: 0,
  updatedAt: 0,
  tags: [],
  permissionKeys: [],
}
const runningRun: TestAgentRun = {
  result: undefined,
  status: 'running',
  elapsedSeconds: null,
  currentInvocationId: undefined,
  tracing: false,
}
const succeededRun: TestAgentRun = {
  result: {
    error_code: null,
    error_message: null,
    invocation_id: 'sample',
    metadata: {},
    outputs: { text: sampleAgent.response },
    state: 'succeeded',
    statistics: {
      attempt_count: 1,
      elapsed_time: 1.1,
      token_reporting_denominator: 1,
      token_reporting_numerator: 1,
      total_tokens: 1573,
    },
  },
  status: 'succeeded',
  elapsedSeconds: 1.1,
  currentInvocationId: 'sample',
  tracing: false,
}

const easeInOut = (p: number) => (p < 0.5 ? 2 * p * p : 1 - (-2 * p + 2) ** 2 / 2)

/** Where the camera points: the whole page, or a close-up on part of the drawer. */
type Shot = 'wide' | 'task' | 'run' | 'results'
const shots: readonly (readonly [seconds: number, shot: Shot])[] = [
  [0, 'wide'],
  [zoomFrom, 'task'],
  [toRunFrom, 'run'],
  [toResultsFrom, 'results'],
]

/**
 * Opening the test drawer from an agent's Overview, filling the task from a sample request, then
 * scrolling to send it and landing on the sample agent's response.
 */
export function ExternalAgentGuideTestScene({
  playback,
  onPlaybackChange,
}: ExternalAgentGuideSceneProps) {
  return (
    <ExternalAgentGuideSceneFrame
      script={script}
      playback={playback}
      onPlaybackChange={onPlaybackChange}
    >
      <Camera>
        <OverviewOutline />
        <TestDrawer />
      </Camera>
    </ExternalAgentGuideSceneFrame>
  )
}

/**
 * Pushes in on the drawer once it opens, then pans down it: to the task, the run button, and the
 * result. Each close-up is measured from the laid-out drawer, so copy and locale never cut it, and
 * stays within the stage, so nothing outside the page shows.
 */
function Camera({ children }: { children: ReactNode }) {
  const { targets } = useScene()
  const ref = useRef<HTMLDivElement>(null)

  useSceneWrite(({ seconds }) => {
    const camera = ref.current
    const drawer = targets.get('drawer')
    const run = targets.get('run')
    if (!camera || !drawer || !run) return
    const cameraRect = camera.getBoundingClientRect()
    if (!cameraRect.width) return
    const k = cameraRect.width / camera.offsetWidth
    const top = (element: HTMLElement) => (element.getBoundingClientRect().top - cameraRect.top) / k
    const drawerRect = drawer.getBoundingClientRect()
    const drawerCenter = (drawerRect.left - cameraRect.left + drawerRect.width / 2) / k
    const viewHeight = stage.height / zoom
    const place = (shot: Shot) => {
      if (shot === 'wide') return { scale: 1, x: 0, y: 0 }
      const focus =
        shot === 'task'
          ? top(drawer) - 12
          : shot === 'run'
            ? top(run) + run.offsetHeight / 2 - viewHeight * 0.62
            : top(run) - 16
      const y = Math.min(Math.max(focus, 0), stage.height - viewHeight)
      const x = Math.min(
        Math.max(stage.width / 2 - zoom * drawerCenter, stage.width * (1 - zoom)),
        0,
      )
      return { scale: zoom, x, y: -zoom * y }
    }
    let index = 0
    shots.forEach(([at], i) => {
      if (at <= seconds) index = i
    })
    const [at, shot] = shots[index]!
    const from = place(shots[Math.max(0, index - 1)]![1])
    const to = place(shot)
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

/** The Overview page: its header in full, the sections below as outlines. */
function OverviewOutline() {
  const { t } = useTranslation(['agentRoster'])
  const testRef = useSceneTarget('test')
  const testHovered = useSceneHovered('test')

  return (
    <div className="absolute inset-0 flex flex-col bg-background-default">
      <div className="flex shrink-0 items-center gap-4 p-6">
        <ExternalAgentIdentity agent={sampleListItem} heading="h2" />
        <div className="flex items-center gap-2">
          <Button variant="secondary">
            {t(($) => $['external.overview.manage'])}
            <span aria-hidden className="i-ri-arrow-down-s-line size-4" />
          </Button>
          <Button
            ref={testRef}
            variant="secondary"
            className={cn(testHovered && sceneHoverClassName.secondary)}
          >
            <span aria-hidden className="i-ri-play-circle-line size-4" />
            {t(($) => $['external.overview.test'])}
          </Button>
          <Button variant="primary">
            <span aria-hidden className="i-ri-add-line size-4" />
            {t(($) => $['external.overview.createApp'])}
            <span aria-hidden className="i-ri-arrow-down-s-line size-4" />
          </Button>
        </div>
      </div>
      <div className="grid grid-cols-[minmax(0,1fr)_380px] items-start gap-10 px-6">
        <div className="flex flex-col gap-8 pt-4">
          <section>
            <p className="pb-2 body-lg-regular font-medium text-text-secondary">
              {t(($) => $['external.overview.about'])}
            </p>
            <p className="body-md-regular text-text-secondary">{sampleListItem.description}</p>
          </section>
          <section className="flex flex-col gap-2">
            <p className="body-lg-regular font-medium text-text-secondary">
              {t(($) => $['external.overview.skills'])}
            </p>
            <div className="flex h-24 flex-col gap-2 rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg p-4">
              <p className="system-sm-semibold text-text-secondary">{sampleAgent.skill}</p>
              <div className="h-2.5 w-3/4 rounded-sm bg-background-default-lighter" />
            </div>
          </section>
        </div>
        <div className="mt-6 flex flex-col gap-4">
          {[
            t(($) => $['external.overview.connection']),
            t(($) => $['external.overview.tracing']),
            t(($) => $['external.overview.serviceDetails']),
          ].map((title) => (
            <div
              key={title}
              className="flex h-24 flex-col gap-2 rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg p-4 first:h-36"
            >
              <p className="system-sm-semibold text-text-secondary">{title}</p>
              <div className="h-2.5 w-3/4 rounded-sm bg-background-default-lighter" />
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}

function TestDrawer() {
  const { t } = useTranslation(['agentRoster', 'common'])
  const open = useTimeline(within(drawerOpensAt))
  const filled = useTimeline(within(filledAt))
  const running = useTimeline(within(runFrom, succeededFrom))
  const succeeded = useTimeline(within(succeededFrom))
  const exampleRef = useSceneTarget('example')
  const exampleHovered = useSceneHovered('example')
  const drawerRef = useSceneTarget('drawer')
  const runRef = useSceneTarget('run')
  const runHovered = useSceneHovered('run')
  const ran = running || succeeded

  return (
    <>
      <div
        className={cn(
          'absolute inset-0 bg-background-overlay',
          open ? 'opacity-100 duration-200 motion-safe:transition-opacity' : 'opacity-0',
        )}
      />
      <div
        ref={drawerRef}
        className={cn(
          'absolute inset-e-2 top-16 bottom-2 flex w-100 flex-col overflow-hidden rounded-2xl bg-components-panel-bg shadow-xl ring-[0.5px] ring-components-panel-border',
          open
            ? 'translate-x-0 duration-200 ease-out motion-safe:transition-transform'
            : 'translate-x-[calc(100%+8px)] rtl:-translate-x-[calc(100%+8px)]',
        )}
      >
        <div className="relative shrink-0 px-4 pt-3.5 pb-1">
          <p className="pe-16 system-xl-semibold text-text-primary">
            {t(($) => $['external.overview.test'])}
          </p>
          <p className="mt-0.5 system-xs-regular text-text-tertiary">
            {running
              ? t(($) => $['external.overview.testRun.runningDescription'])
              : t(($) => $['external.overview.testDescription'])}
          </p>
          <div className="absolute inset-e-2.5 top-2.5 flex">
            <IconButton size="lg" aria-label={t(($) => $['external.overview.expandTest'])}>
              <span aria-hidden className="i-ri-expand-diagonal-line size-4" />
            </IconButton>
            <IconButton size="lg" aria-label={t(($) => $['operation.close'], { ns: 'common' })}>
              <span aria-hidden className="i-ri-close-line size-4" />
            </IconButton>
          </div>
        </div>
        <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-hidden px-4 pt-3 pb-4">
          <div className="space-y-2">
            <Field>
              <FieldLabel className="system-xs-medium">
                {t(($) => $['external.overview.testRequest'])}
              </FieldLabel>
              <Textarea
                key={filled ? 'filled' : 'empty'}
                readOnly
                defaultValue={filled ? sampleAgent.request : ''}
                placeholder={t(($) => $['external.overview.testRequestPlaceholder'])}
                className={cn(
                  ran
                    ? 'field-sizing-content h-auto min-h-0 resize-none bg-components-input-bg-disabled text-text-secondary'
                    : 'h-30 min-h-30 resize-y',
                  !ran && sceneFocusRingClassName,
                )}
              />
            </Field>
            {!ran && (
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
                <span className="system-xs-regular text-text-tertiary">
                  {t(($) => $['external.overview.examples'])}
                </span>
                <Button
                  ref={exampleRef}
                  size="small"
                  variant="secondary"
                  className={cn(
                    'h-auto min-h-6 max-w-full py-1 whitespace-normal',
                    exampleHovered && sceneHoverClassName.secondary,
                  )}
                >
                  {sampleAgent.skill}
                </Button>
              </div>
            )}
          </div>
          {!ran && (
            <Fieldset>
              <FieldsetLegend className="mb-1 py-1 system-xs-medium">
                {t(($) => $['external.overview.attachments'])}
              </FieldsetLegend>
              <div className="flex gap-1">
                <Button
                  variant="tertiary"
                  size="large"
                  className="h-auto min-h-9 min-w-0 flex-1 rounded-lg px-2 py-2 whitespace-normal"
                >
                  <span aria-hidden className="i-ri-upload-cloud-2-line size-4 shrink-0" />
                  {t(($) => $['external.overview.localUpload'])}
                </Button>
                <Button
                  variant="tertiary"
                  size="large"
                  className="h-auto min-h-9 min-w-0 flex-1 rounded-lg px-2 py-2 whitespace-normal"
                >
                  <span aria-hidden className="i-ri-link size-4 shrink-0" />
                  {t(($) => $['external.overview.pasteFileLink'])}
                </Button>
              </div>
              <p className="mt-1.5 system-xs-regular text-text-tertiary">
                {t(($) => $['external.overview.testRun.supportedFileTypes'], {
                  types: 'Text (.txt)',
                })}
              </p>
            </Fieldset>
          )}
          <Button
            ref={runRef}
            variant={running ? 'secondary' : 'primary'}
            size={running ? 'medium' : 'large'}
            disabled={!filled}
            className={cn(
              'w-full shrink-0 rounded-lg',
              runHovered && !running && sceneHoverClassName.primary,
            )}
          >
            <span
              aria-hidden
              className={cn('size-4', running ? 'i-ri-stop-circle-line' : 'i-ri-play-line')}
            />
            {running
              ? t(($) => $['external.overview.testRun.stop'])
              : t(($) => $['external.overview.sendRequest'])}
            {!running && (
              <KbdGroup aria-hidden>
                <Kbd color="white">⌘</Kbd>
                <Kbd color="white">↵</Kbd>
              </KbdGroup>
            )}
          </Button>
          {ran && (
            <div
              key={running ? 'running' : 'succeeded'}
              className="mt-2 shrink-0 motion-safe:transition-opacity motion-safe:duration-300 motion-safe:starting:opacity-0"
            >
              <TestAgentResults
                run={running ? runningRun : succeededRun}
                tab="result"
                onTabChange={() => {}}
              />
            </div>
          )}
        </div>
      </div>
    </>
  )
}
