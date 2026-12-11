'use client'

import type { ReactNode } from 'react'
import type { ExternalAgentGuidePlayback, SceneScript } from './external-agent-guide-scene-context'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { Infotip, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { Input } from '@langgenius/dify-ui/input'
import { SegmentedControl, SegmentedControlItem } from '@langgenius/dify-ui/segmented-control'
import { Select, SelectLabel, SelectTrigger, SelectValue } from '@langgenius/dify-ui/select'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import { useTimeline } from '@/app/components/base/timeline/use-timeline'
import { useSceneHovered, useSceneTarget, within } from './external-agent-guide-scene-context'
import { ExternalAgentGuideSceneFrame } from './external-agent-guide-scene-frame'
import { ExternalConnectionSteps } from './external-connection-steps'

const dialogOpensAt = 1
const zoomFrom = 1.2
const typing = [1.9, 2.9] as const
const verifyingFrom = 3.55
const detailsFrom = 4.1
const script: SceneScript<'connect' | 'verify'> = {
  stage: { width: 1064, height: 598 },
  duration: 5.7,
  path: [
    [0, { x: 0.62, y: 0.78 }],
    [0.8, 'connect'],
    [dialogOpensAt, 'connect'],
    [2, { x: 0.7, y: 0.62 }],
    [3, { x: 0.7, y: 0.62 }],
    [3.4, 'verify'],
    [detailsFrom, 'verify'],
    [4.5, { x: 0.78, y: 0.26 }],
  ],
}
// oxlint-disable-next-line shadcn/no-restyle -- An inert replay cannot focus; it draws the ring the autofocused field shows.
const focusedControlClassName = 'bg-components-input-bg-active outline-2 outline-solid'

/**
 * The Agents page from afar, its Connect button pressed, then a push into the connect dialog to
 * paste an endpoint, verify it and land on the agent's verified card.
 */
export function ExternalAgentGuideConnectScene({
  endpoint,
  agentName,
  skill,
  playback,
  onPlaybackChange,
}: {
  endpoint: string
  agentName: string
  skill: string
  playback: ExternalAgentGuidePlayback
  onPlaybackChange: (playback: ExternalAgentGuidePlayback) => void
}) {
  return (
    <ExternalAgentGuideSceneFrame
      script={script}
      playback={playback}
      onPlaybackChange={onPlaybackChange}
    >
      <Camera>
        <AgentsPage />
        <ConnectDialog endpoint={endpoint} agentName={agentName} skill={skill} />
      </Camera>
    </ExternalAgentGuideSceneFrame>
  )
}

/** Pushes in on the dialog once it opens; the loop cuts back to the wide shot. */
function Camera({ children }: { children: ReactNode }) {
  const zoomed = useTimeline(within(zoomFrom))
  return (
    <div
      className={cn(
        'absolute inset-0 origin-center',
        zoomed &&
          'scale-140 transition-[scale] duration-600 ease-in-out motion-reduce:transition-none',
      )}
    >
      {children}
    </div>
  )
}

function AgentsPage() {
  const { t } = useTranslation(['agentRoster', 'navigation'])
  const connectRef = useSceneTarget('connect')
  const connectHovered = useSceneHovered('connect')
  const statusOptions = [
    { value: 'all', label: t(($) => $['roster.filters.all']) },
    { value: 'enabled', label: t(($) => $['external.filters.enabled']) },
    { value: 'disabled', label: t(($) => $['external.filters.disabled']) },
  ]

  return (
    <div className="absolute inset-0 flex bg-background-body">
      <div className="flex w-52 shrink-0 flex-col gap-2 px-3 py-4">
        <div className="mb-3 h-6 w-16 rounded-md bg-background-default-lighter" />
        {[0, 1, 2, 3, 4, 5, 6].map((item) => (
          <div
            key={item}
            className={cn(
              'h-8 rounded-lg',
              item === 2 ? 'bg-state-base-hover' : 'bg-background-default-lighter opacity-60',
            )}
          />
        ))}
      </div>
      <div className="flex min-w-0 flex-1 flex-col px-8 pt-4">
        <p className="text-[18px]/[21.6px] font-semibold text-text-primary">
          {t(($) => $['roster.title'])}
        </p>
        <div className="mt-3.5 flex gap-4 border-b border-components-panel-border-subtle">
          <span className="py-2 text-[13px]/4 font-medium text-text-tertiary uppercase">
            {t(($) => $['roster.tabs.dify'])}
          </span>
          <span className="-mb-px border-b-2 border-components-tab-active py-2 text-[13px]/4 font-medium text-text-primary uppercase">
            {t(($) => $['roster.tabs.external'])}
          </span>
        </div>
        <div className="flex items-center gap-2 pt-3.5 pb-2">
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
          <Button
            ref={connectRef}
            variant="primary"
            className={cn(
              'ms-auto',
              connectHovered &&
                'bg-components-button-primary-bg-hover shadow-xs shadow-shadow-shadow-3',
            )}
          >
            <span aria-hidden className="i-ri-add-line size-4" />
            {t(($) => $['external.connect'])}
          </Button>
        </div>
        <div className="relative mt-2 grid flex-1 grid-cols-3 gap-3">
          {[0, 1, 2, 3, 4, 5].map((card) => (
            <div key={card} className="h-43 rounded-xl bg-background-default-lighter opacity-75" />
          ))}
          <div className="absolute inset-0 bg-linear-to-b from-background-body-transparent to-background-body" />
          <div className="absolute inset-x-0 top-24 flex flex-col items-center gap-3 system-sm-regular text-text-tertiary">
            <span className="flex size-14 items-center justify-center rounded-xl border border-dashed border-divider-regular bg-components-card-bg">
              <span aria-hidden className="i-ri-robot-line size-6" />
            </span>
            {t(($) => $['external.empty'])}
          </div>
        </div>
      </div>
    </div>
  )
}

function ConnectDialog({
  endpoint,
  agentName,
  skill,
}: {
  endpoint: string
  agentName: string
  skill: string
}) {
  const { t } = useTranslation(['agentRoster', 'common'])
  const open = useTimeline(within(dialogOpensAt))

  return (
    <div
      className={cn(
        'absolute inset-0 flex items-center justify-center bg-background-overlay',
        open
          ? 'opacity-100 transition-opacity duration-150 motion-reduce:transition-none'
          : 'opacity-0',
      )}
    >
      <div
        className={cn(
          'relative flex w-150 flex-col rounded-2xl border-[0.5px] border-components-panel-border bg-components-panel-bg px-6 shadow-xl',
          open
            ? 'scale-100 transition-[scale] duration-150 motion-reduce:transition-none'
            : 'scale-95',
        )}
      >
        <div className="flex flex-col gap-1 pe-8 pt-6 pb-3">
          <p className="title-2xl-semi-bold text-text-primary">{t(($) => $['external.connect'])}</p>
          <p className="system-xs-regular text-text-tertiary">
            {t(($) => $['external.connection.description'])}
          </p>
        </div>
        <span className="absolute inset-e-5 top-5 flex size-8 items-center justify-center text-text-tertiary">
          <span aria-hidden className="i-ri-close-line size-4.5" />
        </span>
        <ConnectBody endpoint={endpoint} agentName={agentName} skill={skill} />
      </div>
    </div>
  )
}

function ConnectBody({
  endpoint,
  agentName,
  skill,
}: {
  endpoint: string
  agentName: string
  skill: string
}) {
  const details = useTimeline(within(detailsFrom))
  return details ? (
    <VerifiedDetails agentName={agentName} skill={skill} />
  ) : (
    <ConnectionForm endpoint={endpoint} />
  )
}

function ConnectionForm({ endpoint }: { endpoint: string }) {
  const { t } = useTranslation(['agentRoster', 'common'])
  const verifying = useTimeline(within(verifyingFrom))
  const verifyRef = useSceneTarget('verify')
  const verifyHovered = useSceneHovered('verify')

  return (
    <>
      <div className="flex flex-col gap-4 py-3">
        <ExternalConnectionSteps step="connection" />
        <Field className="flex flex-col gap-1.5">
          <div className="flex items-center gap-0.5">
            <FieldLabel>{t(($) => $['external.connection.endpoint'])}</FieldLabel>
            <Infotip>
              <InfotipTrigger aria-label={t(($) => $['external.connection.endpoint'])} />
            </Infotip>
          </div>
          <TypedEndpoint endpoint={endpoint} focused={!verifying} />
        </Field>
        <div className="h-px bg-divider-subtle" />
        <Field className="flex flex-col gap-1.5">
          <Select
            items={[{ value: 'none', label: t(($) => $['external.connection.none']) }]}
            value="none"
          >
            <div className="flex flex-col gap-1">
              <SelectLabel>{t(($) => $['external.connection.authentication'])}</SelectLabel>
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
            </div>
          </Select>
        </Field>
      </div>
      <div className="flex items-center justify-end gap-2 pt-5 pb-6">
        <Button variant="secondary">{t(($) => $['operation.cancel'], { ns: 'common' })}</Button>
        <Button
          ref={verifyRef}
          variant="primary"
          loading={verifying}
          className={cn(
            verifyHovered &&
              !verifying &&
              'bg-components-button-primary-bg-hover shadow-xs shadow-shadow-shadow-3',
          )}
        >
          {verifying
            ? t(($) => $['external.connection.verifying'])
            : t(($) => $['external.connection.verify'])}
        </Button>
      </div>
    </>
  )
}

/** The endpoint typed in keystroke by keystroke; only this field renders as it changes. */
function TypedEndpoint({ endpoint, focused }: { endpoint: string; focused: boolean }) {
  const [from, to] = typing
  const typed = useTimeline(({ seconds }) =>
    Math.round(endpoint.length * Math.min(1, Math.max(0, (seconds - from) / (to - from)))),
  )
  return (
    <Input
      readOnly
      value={endpoint.slice(0, typed)}
      placeholder="https://"
      className={cn(focused && focusedControlClassName)}
    />
  )
}

function VerifiedDetails({ agentName, skill }: { agentName: string; skill: string }) {
  const { t } = useTranslation(['agentRoster', 'common'])

  return (
    <div className="space-y-4 py-3">
      <ExternalConnectionSteps step="details" />
      <section className="space-y-3 rounded-[10px] bg-background-section px-4 py-3.5">
        <div className="flex flex-wrap items-center gap-3">
          <AppIcon
            size="medium"
            shape="circle"
            fallback={{
              content: '🔗',
              background: 'var(--color-components-icon-bg-midnight-soft)',
            }}
          />
          <div className="min-w-0 flex-1">
            <p className="system-sm-semibold wrap-break-word text-text-primary">{agentName}</p>
            <p className="system-xs-regular text-text-tertiary">A2A 1.0</p>
          </div>
          <Badge tone="success" size="md">
            {t(($) => $['external.connection.verified'])}
          </Badge>
        </div>
        <p className="system-xs-regular text-text-secondary">
          {t(($) => $['external.connection.authNotExercised'])}
        </p>
        <div className="h-px bg-divider-subtle" />
        <div className="space-y-1.5">
          <p className="system-xs-regular text-text-tertiary">
            {t(($) => $['external.connection.skills'])}
          </p>
          <Badge size="md">
            <span aria-hidden className="i-ri-box-3-line size-3 shrink-0" />
            <span className="wrap-break-word">{skill}</span>
          </Badge>
        </div>
      </section>
      <Field className="flex flex-col gap-1.5">
        <FieldLabel>{t(($) => $['roster.createForm.nameLabel'])}</FieldLabel>
        <Input readOnly value={agentName} />
      </Field>
    </div>
  )
}
