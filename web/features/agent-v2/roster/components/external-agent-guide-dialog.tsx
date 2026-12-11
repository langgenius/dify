'use client'

import type { ReactNode, RefObject } from 'react'
import type { ExternalAgentGuideEntryPoint } from './external-agent-guide-analytics'
import type { ExternalAgentGuidePlayback } from './external-agent-guide-scene-context'
import { Button, buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  DialogBody,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { Input } from '@langgenius/dify-ui/input'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useAtomValue } from 'jotai'
import dynamic from 'next/dynamic'
import { useEffect, useEffectEvent, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { createTemplateAppHref } from '@/app/components/apps/query-params'
import { CopyFeedback } from '@/app/components/base/copy-feedback'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import Link from '@/next/link'
import { hasPermission } from '@/utils/permission'
import { useExternalAgentGuideTracking } from './external-agent-guide-analytics'

const steps = ['connect', 'test', 'orchestrate'] as const
const sampleEndpoint =
  'https://byoa-template.dify.ai/t/b2b-lead-scoring/.well-known/agent-card.json'
const lastStep = steps.length - 1
const sampleAgent = {
  name: 'B2B Lead Scoring Agent',
  skill: 'Score & Qualify B2B Lead',
  request:
    'Lead: Sarah Chen, VP of Engineering at Acme FinTech (450 employees). Budget: $45,000/year. Looking to roll out an enterprise platform into production this quarter with SSO and SOC 2 compliance.',
}
const sampleDifyAgents = [
  {
    name: 'Support Assistant',
    role: 'Customer support',
    icon: '🎧',
    background: 'var(--color-components-icon-bg-blue-soft)',
  },
  {
    name: 'Research Analyst',
    role: 'Market research',
    icon: '🔎',
    background: 'var(--color-components-icon-bg-indigo-soft)',
  },
] as const

function SceneLoading() {
  return (
    <div className="aspect-video w-full rounded-xl bg-background-section @max-[480px]:hidden" />
  )
}

const ExternalAgentGuideConnectScene = dynamic(
  () =>
    import('./external-agent-guide-connect-scene').then((m) => m.ExternalAgentGuideConnectScene),
  { ssr: false, loading: SceneLoading },
)
const ExternalAgentGuideTestScene = dynamic(
  () => import('./external-agent-guide-test-scene').then((m) => m.ExternalAgentGuideTestScene),
  { ssr: false, loading: SceneLoading },
)
const ExternalAgentGuideOrchestrateScene = dynamic(
  () =>
    import('./external-agent-guide-orchestrate-scene').then(
      (m) => m.ExternalAgentGuideOrchestrateScene,
    ),
  { ssr: false, loading: SceneLoading },
)

type GuideStepKey = (typeof steps)[number]

export type ExternalAgentGuideConnection =
  | 'available'
  | 'admin_required'
  | 'execution_disabled'
  | 'unavailable'

type ExternalAgentGuideDialogContentProps = {
  entryPoint: ExternalAgentGuideEntryPoint
  connection: ExternalAgentGuideConnection
  onConnect: () => void
  onClose: () => void
}

export function ExternalAgentGuideDialogContent({
  onConnect,
  ...props
}: ExternalAgentGuideDialogContentProps) {
  const primaryRef = useRef<HTMLButtonElement>(null)
  const handingOffRef = useRef(false)

  return (
    <DialogContent
      className="w-145"
      initialFocus={primaryRef}
      finalFocus={() => !handingOffRef.current}
    >
      <GuideSession
        {...props}
        primaryRef={primaryRef}
        onConnect={() => {
          handingOffRef.current = true
          onConnect()
        }}
      />
    </DialogContent>
  )
}

function GuideSession({
  entryPoint,
  connection,
  onConnect,
  onClose,
  primaryRef,
}: ExternalAgentGuideDialogContentProps & { primaryRef: RefObject<HTMLButtonElement | null> }) {
  const { t } = useTranslation(['agentRoster', 'common'])
  const [step, setStep] = useState(0)
  const [playback, setPlayback] = useState<ExternalAgentGuidePlayback>('auto')
  const track = useExternalAgentGuideTracking()
  const canBrowseTemplates = hasPermission(
    useAtomValue(workspacePermissionKeysAtom),
    'app.create_and_management',
  )
  const onSessionStart = useEffectEvent(() => {
    track({ action: 'opened', entry_point: entryPoint })
    track({ action: 'step_viewed', step: 1 })
  })
  const onSessionEnd = useEffectEvent(() =>
    track(step === lastStep ? { action: 'completed' } : { action: 'skipped', step: step + 1 }),
  )
  const atLastStep = step === lastStep

  useEffect(() => {
    onSessionStart()
    return () => onSessionEnd()
  }, [])

  function goTo(next: number) {
    setStep(next)
    track({ action: 'step_viewed', step: next + 1 })
  }

  function handlePrimary() {
    if (!atLastStep) {
      goTo(step + 1)
      return
    }
    if (connection === 'available') {
      track({ action: 'cta_clicked', cta: 'connect' })
      onConnect()
    } else {
      track({ action: 'cta_clicked', cta: 'dismiss' })
      onClose()
    }
  }

  return (
    <>
      <DialogHeader>
        <div aria-live="polite" className="flex flex-col gap-1">
          <div className="flex items-center gap-2">
            <div aria-hidden className="flex items-center gap-1">
              {steps.map((key, index) => (
                <span
                  key={key}
                  className={cn(
                    'h-1 rounded-full transition-[width,background-color] motion-reduce:transition-none',
                    index === step ? 'w-4 bg-state-accent-solid' : 'w-1 bg-divider-regular',
                  )}
                />
              ))}
            </div>
            <p className="system-xs-medium text-text-accent">
              {t(($) => $['external.guide.step'], { current: step + 1, total: steps.length })}
            </p>
          </div>
          <DialogTitle>
            <StepStack step={step}>{(key) => t(($) => $[`external.guide.${key}.title`])}</StepStack>
          </DialogTitle>
          <DialogDescription>
            <StepStack step={step}>
              {(key) =>
                t(($) => $[`external.guide.${key}.description`], {
                  endpoint: t(($) => $['external.connection.endpoint']),
                  overview: t(($) => $['external.overview.title']),
                  test: t(($) => $['external.overview.test']),
                  examples: t(($) => $['external.overview.examples']),
                  external: t(($) => $['roster.nodeSelector.tabs.external']),
                })
              }
            </StepStack>
          </DialogDescription>
        </div>
        <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </DialogHeader>
      <DialogBody className="@container flex flex-col gap-3">
        {step === 0 && (
          <ExternalAgentGuideConnectScene
            endpoint={sampleEndpoint}
            agentName={sampleAgent.name}
            skill={sampleAgent.skill}
            playback={playback}
            onPlaybackChange={setPlayback}
          />
        )}
        {step === 1 && (
          <ExternalAgentGuideTestScene
            sampleName={sampleAgent.skill}
            sampleRequest={sampleAgent.request}
            playback={playback}
            onPlaybackChange={setPlayback}
          />
        )}
        {step === 2 && (
          <ExternalAgentGuideOrchestrateScene
            agentName={sampleAgent.name}
            difyAgents={sampleDifyAgents}
            playback={playback}
            onPlaybackChange={setPlayback}
          />
        )}
        <StepStack step={step} as="div">
          {(key) =>
            key === 'connect' ? (
              <SampleAgentPopover track={track} />
            ) : key === 'orchestrate' ? (
              <div className="flex flex-col gap-3 system-xs-regular text-text-tertiary">
                {canBrowseTemplates && <p>{t(($) => $['external.guide.templateHint'])}</p>}
                {connection === 'admin_required' && (
                  <p>{t(($) => $['external.guide.adminRequired'])}</p>
                )}
                {connection === 'execution_disabled' && (
                  <p>{t(($) => $['external.api.executionDisabled'])}</p>
                )}
              </div>
            ) : null
          }
        </StepStack>
      </DialogBody>
      <DialogFooter>
        <Button variant="secondary" onClick={() => (step === 0 ? onClose() : goTo(step - 1))}>
          {step === 0
            ? t(($) => $['operation.skip'], { ns: 'common' })
            : t(($) => $['operation.back'], { ns: 'common' })}
        </Button>
        {atLastStep && canBrowseTemplates && (
          <Link
            href={createTemplateAppHref}
            className={buttonVariants({ variant: 'secondary' })}
            onClick={() => {
              track({ action: 'cta_clicked', cta: 'templates' })
              onClose()
            }}
          >
            {t(($) => $['external.guide.browseTemplates'])}
          </Link>
        )}
        <Button ref={primaryRef} variant="primary" onClick={handlePrimary}>
          {!atLastStep
            ? t(($) => $['external.guide.next'])
            : connection === 'available'
              ? t(($) => $['external.connect'])
              : t(($) => $['external.guide.gotIt'])}
        </Button>
      </DialogFooter>
    </>
  )
}

function StepStack({
  step,
  as: Cell = 'span',
  children,
}: {
  step: number
  as?: 'span' | 'div'
  children: (key: GuideStepKey) => ReactNode
}) {
  return (
    <Cell className="grid">
      {steps.map((key, index) => (
        <Cell
          key={key}
          aria-hidden={index !== step || undefined}
          inert={index !== step}
          className={cn('col-start-1 row-start-1', index !== step && 'invisible')}
        >
          {children(key)}
        </Cell>
      ))}
    </Cell>
  )
}

function SampleAgentPopover({
  track,
}: {
  track: ReturnType<typeof useExternalAgentGuideTracking>
}) {
  const { t } = useTranslation(['agentRoster'])

  return (
    <Popover
      onOpenChange={(open) => {
        if (open) track({ action: 'sandbox_popover_opened' })
      }}
    >
      <PopoverTrigger
        openOnHover
        delay={150}
        className="inline-flex items-center gap-1 rounded-md system-xs-regular text-text-tertiary hover:text-text-secondary data-popup-open:text-text-secondary"
      >
        <span aria-hidden className="i-ri-flask-line size-3.5" />
        <span className="underline decoration-dotted underline-offset-2">
          {t(($) => $['external.guide.sample.trigger'])}
        </span>
      </PopoverTrigger>
      <PopoverContent side="bottom" align="start" sideOffset={4} className="w-90 p-3">
        <p className="system-xs-regular text-text-tertiary">
          {t(($) => $['external.guide.sample.note'])}
        </p>
        <div className="mt-3 flex flex-col gap-3">
          <Field>
            <FieldLabel>{t(($) => $['external.connection.endpoint'])}</FieldLabel>
            <InputGroup>
              <InputGroupInput value={sampleEndpoint} readOnly />
              <InputGroupAddon align="inline-end">
                <CopyFeedback
                  content={sampleEndpoint}
                  copyLabel={t(($) => $['external.guide.sample.copy'])}
                  onClick={() => track({ action: 'sandbox_url_copied' })}
                />
              </InputGroupAddon>
            </InputGroup>
          </Field>
          <Field>
            <FieldLabel>{t(($) => $['external.connection.authentication'])}</FieldLabel>
            <Input value={t(($) => $['external.connection.none'])} readOnly />
          </Field>
        </div>
      </PopoverContent>
    </Popover>
  )
}
