'use client'

import type { ExternalAgentGuidePlayback, SceneScript } from './external-agent-guide-scene-context'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Kbd, KbdGroup } from '@langgenius/dify-ui/kbd'
import { Textarea } from '@langgenius/dify-ui/textarea'
import { useTranslation } from 'react-i18next'
import { useTimeline } from '@/app/components/base/timeline/use-timeline'
import { useSceneHovered, useSceneTarget, within } from './external-agent-guide-scene-context'
import { ExternalAgentGuideSceneFrame } from './external-agent-guide-scene-frame'

const drawerOpensAt = 1
const filledAt = 2.25
const script: SceneScript<'test' | 'example'> = {
  stage: { width: 709, height: 399 },
  duration: 3.6,
  path: [
    [0, { x: 0.5, y: 0.72 }],
    [0.75, 'test'],
    [drawerOpensAt, 'test'],
    [1.5, { x: 0.72, y: 0.48 }],
    [2.05, 'example'],
  ],
}
const secondaryHoverClassName = 'bg-components-button-secondary-bg-hover'

/** Opening the test drawer from an agent's Overview and filling the task from a sample request. */
export function ExternalAgentGuideTestScene({
  sampleName,
  sampleRequest,
  playback,
  onPlaybackChange,
}: {
  sampleName: string
  sampleRequest: string
  playback: ExternalAgentGuidePlayback
  onPlaybackChange: (playback: ExternalAgentGuidePlayback) => void
}) {
  return (
    <ExternalAgentGuideSceneFrame
      script={script}
      playback={playback}
      onPlaybackChange={onPlaybackChange}
    >
      <OverviewOutline />
      <TestDrawer sampleName={sampleName} sampleRequest={sampleRequest} />
    </ExternalAgentGuideSceneFrame>
  )
}

/** The right side of the Overview page: its actions in full, the rest as outlines. */
function OverviewOutline() {
  const { t } = useTranslation(['agentRoster'])
  const testRef = useSceneTarget('test')
  const testHovered = useSceneHovered('test')

  return (
    <div className="absolute inset-0 bg-background-body">
      <div className="flex justify-end gap-2 px-7 pt-3">
        <Button variant="secondary">
          {t(($) => $['external.overview.manage'])}
          <span aria-hidden className="i-ri-arrow-down-s-line size-4" />
        </Button>
        <Button
          ref={testRef}
          variant="secondary"
          className={cn(testHovered && secondaryHoverClassName)}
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
      <div className="grid grid-cols-[minmax(0,1fr)_380px] gap-5 ps-0 pe-6 pt-12">
        <div className="flex flex-col gap-3 pt-1">
          <div className="h-3 w-full rounded-sm bg-background-default-lighter" />
          <div className="h-3 w-4/5 rounded-sm bg-background-default-lighter" />
          <div className="h-3 w-2/3 rounded-sm bg-background-default-lighter" />
        </div>
        <div className="flex flex-col gap-3">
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

function TestDrawer({ sampleName, sampleRequest }: { sampleName: string; sampleRequest: string }) {
  const { t } = useTranslation(['agentRoster', 'common'])
  const open = useTimeline(within(drawerOpensAt))
  const filled = useTimeline(within(filledAt))
  const exampleRef = useSceneTarget('example')
  const exampleHovered = useSceneHovered('example')

  return (
    <>
      <div
        className={cn(
          'absolute inset-0 bg-background-overlay',
          open
            ? 'opacity-100 transition-opacity duration-200 motion-reduce:transition-none'
            : 'opacity-0',
        )}
      />
      <div
        className={cn(
          'absolute inset-e-2 top-10 flex h-180 w-100 flex-col rounded-2xl bg-components-panel-bg shadow-xl ring-[0.5px] ring-components-panel-border',
          open
            ? 'translate-x-0 transition-transform duration-200 ease-out motion-reduce:transition-none'
            : 'translate-x-[calc(100%+8px)] rtl:-translate-x-[calc(100%+8px)]',
        )}
      >
        <div className="relative shrink-0 px-4 pt-3.5 pb-1">
          <p className="pe-16 system-xl-semibold text-text-primary">
            {t(($) => $['external.overview.test'])}
          </p>
          <p className="mt-0.5 system-xs-regular text-text-tertiary">
            {t(($) => $['external.overview.testDescription'])}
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
        <div className="flex flex-col gap-3 px-4 pt-3 pb-4">
          <div className="space-y-2">
            <Field>
              <FieldLabel className="system-xs-medium">
                {t(($) => $['external.overview.testRequest'])}
              </FieldLabel>
              <Textarea
                key={filled ? 'filled' : 'empty'}
                readOnly
                defaultValue={filled ? sampleRequest : ''}
                placeholder={t(($) => $['external.overview.testRequestPlaceholder'])}
                // oxlint-disable-next-line shadcn/no-restyle -- An inert replay cannot focus; it draws the ring the autofocused field shows.
                className="h-30 min-h-30 resize-y bg-components-input-bg-active outline-2 outline-solid"
              />
            </Field>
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
                  exampleHovered && secondaryHoverClassName,
                )}
              >
                {sampleName}
              </Button>
            </div>
          </div>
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
          <Button variant="primary" size="large" disabled={!filled} className="w-full rounded-lg">
            <span aria-hidden className="i-ri-play-line size-4" />
            {t(($) => $['external.overview.sendRequest'])}
            <KbdGroup aria-hidden>
              <Kbd color="white">⌘</Kbd>
              <Kbd color="white">↵</Kbd>
            </KbdGroup>
          </Button>
        </div>
      </div>
    </>
  )
}
