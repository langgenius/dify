'use client'

import type { ExternalAgentVerificationResponse } from '@dify/contracts/api/console/external-agents/types.gen'
import type { SceneScript } from './scene-context'
import type { ExternalAgentGuideSceneProps } from './scene-frame'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { DialogBody, DialogFooter, DialogHeader } from '@langgenius/dify-ui/dialog'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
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
import { useTranslation } from 'react-i18next'
import { useTimeline } from '@/app/components/base/timeline/use-timeline'
import { ExternalAgentDetailsForm } from '../components/external-agent-details-form'
import { ExternalConnectionSteps } from '../components/external-connection-steps'
import { sampleAgent } from './sample'
import {
  sceneFocusRingClassName,
  sceneHoverClassName,
  useSceneBeat,
  useSceneTarget,
} from './scene-context'
import { ExternalAgentGuideSceneFrame } from './scene-frame'

const beats = { dialog: 1, verifying: 3.55, details: 4.1 }
const footer = 5.4
const typing = [1.9, 2.9] as const
const script: SceneScript<keyof typeof beats, 'connect' | 'verify' | 'dialog'> = {
  duration: 6.9,
  beats,
  path: [
    [0, { x: 0.62, y: 0.78 }],
    [0.8, 'connect'],
    [beats.dialog, 'connect'],
    [2, { x: 0.7, y: 0.62 }],
    [3, { x: 0.7, y: 0.62 }],
    [3.4, 'verify'],
    [beats.details, 'verify'],
    [4.6, { x: 0.94, y: 0.4 }],
  ],
  shots: [
    [0, { zoom: 1 }],
    [1.2, { zoom: 1.7, x: { on: 'dialog' }, y: { on: 'dialog', edge: 'start', at: 0.07 } }],
    [footer, { zoom: 1.7, x: { on: 'dialog' }, y: { on: 'dialog', edge: 'end', at: 0.96 } }],
  ],
}

/** What verifying the sample endpoint returns, as the details step reads it. */
const sampleVerification: ExternalAgentVerificationResponse = {
  auth_check: 'not_exercised',
  capabilities: {},
  card: {
    name: sampleAgent.name,
    description: sampleAgent.description,
    skills: [{ id: 'score-b2b-lead', name: sampleAgent.skill }],
    supportedInterfaces: [{ protocolVersion: '1.0' }],
  },
  expires_at: '',
  interface_url: sampleAgent.endpoint,
  verification_id: 'sample',
  warnings: { business: [], technical: [] },
}

/**
 * The Agents page from afar, its Connect button pressed, then a push into the connect dialog to
 * paste an endpoint, verify it and land on the agent's verified card.
 */
export function ExternalAgentGuideConnectScene({
  playback,
  onPlaybackChange,
}: ExternalAgentGuideSceneProps) {
  return (
    <ExternalAgentGuideSceneFrame
      script={script}
      playback={playback}
      onPlaybackChange={onPlaybackChange}
    >
      <AgentsPage />
      <ConnectDialog />
    </ExternalAgentGuideSceneFrame>
  )
}

function AgentsPage() {
  const { t } = useTranslation(['agentRoster', 'navigation'])
  const connectRef = useSceneTarget('connect')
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
            className={cn('ms-auto', sceneHoverClassName.primary)}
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

function ConnectDialog() {
  const { t } = useTranslation(['agentRoster', 'common'])
  const open = useSceneBeat() >= beats.dialog
  const dialogRef = useSceneTarget('dialog')

  return (
    <div
      className={cn(
        'absolute inset-0 flex items-center justify-center bg-background-overlay',
        open ? 'opacity-100 duration-150 motion-safe:transition-opacity' : 'opacity-0',
      )}
    >
      <div
        ref={dialogRef}
        className={cn(
          'relative flex w-150 flex-col rounded-2xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-xl',
          open ? 'scale-100 duration-150 motion-safe:transition-[scale]' : 'scale-95',
        )}
      >
        <DialogHeader>
          <p className="title-2xl-semi-bold text-text-primary">{t(($) => $['external.connect'])}</p>
          <p className="system-xs-regular text-text-tertiary">
            {t(($) => $['external.connection.description'])}
          </p>
        </DialogHeader>
        <span className="absolute inset-e-5 top-5 flex size-8 items-center justify-center text-text-tertiary">
          <span aria-hidden className="i-ri-close-line size-4.5" />
        </span>
        <ConnectBody />
      </div>
    </div>
  )
}

function ConnectBody() {
  const details = useSceneBeat() >= beats.details
  return details ? <VerifiedDetails /> : <ConnectionForm />
}

function ConnectionForm() {
  const { t } = useTranslation(['agentRoster', 'common'])
  const verifying = useSceneBeat() >= beats.verifying
  const verifyRef = useSceneTarget('verify')

  return (
    <>
      <DialogBody className="flex flex-col gap-4">
        <ExternalConnectionSteps step="connection" />
        <Field className="flex flex-col gap-1.5">
          <div className="flex items-center gap-0.5">
            <FieldLabel>{t(($) => $['external.connection.endpoint'])}</FieldLabel>
            <Infotip>
              <InfotipTrigger aria-label={t(($) => $['external.connection.endpoint'])} />
            </Infotip>
          </div>
          <TypedEndpoint focused={!verifying} />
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
                <SelectIcon />
              </SelectTrigger>
            </div>
          </Select>
        </Field>
      </DialogBody>
      <DialogFooter>
        <Button variant="secondary">{t(($) => $['operation.cancel'], { ns: 'common' })}</Button>
        <Button
          ref={verifyRef}
          variant="primary"
          loading={verifying}
          className={cn(!verifying && sceneHoverClassName.primary)}
        >
          {verifying
            ? t(($) => $['external.connection.verifying'])
            : t(($) => $['external.connection.verify'])}
        </Button>
      </DialogFooter>
    </>
  )
}

/** The endpoint typed in keystroke by keystroke; only this field renders as it changes. */
function TypedEndpoint({ focused }: { focused: boolean }) {
  const { endpoint } = sampleAgent
  const [from, to] = typing
  const typed = useTimeline(({ seconds }) =>
    Math.round(endpoint.length * Math.min(1, Math.max(0, (seconds - from) / (to - from)))),
  )
  return (
    <Input
      readOnly
      value={endpoint.slice(0, typed)}
      placeholder="https://"
      className={cn(focused && sceneFocusRingClassName)}
    />
  )
}

/** The real details step, filled from the sample agent's card as a verification fills it. */
function VerifiedDetails() {
  return (
    <ExternalAgentDetailsForm
      verification={sampleVerification}
      initialDetails={{ name: sampleAgent.name, role: '', description: sampleAgent.description }}
      onBack={() => {}}
      onSave={() => {}}
      pending={false}
      locked={false}
      canSave
    />
  )
}
