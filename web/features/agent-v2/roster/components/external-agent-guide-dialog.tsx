'use client'

import type { DialogContentProps } from '@langgenius/dify-ui/dialog'
import type { ReactNode, RefObject } from 'react'
import type { ExternalAgentGuideEntryPoint } from './external-agent-guide-analytics'
import type { ExternalAgentGuidePlayback } from './external-agent-guide-scene-context'
import { Button } from '@langgenius/dify-ui/button'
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
import dynamic from 'next/dynamic'
import { useEffect, useEffectEvent, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { CopyFeedback } from '@/app/components/base/copy-feedback'
import { useExternalAgentGuideTracking } from './external-agent-guide-analytics'
import { sampleAgent } from './external-agent-guide-sample'

const steps = ['connect', 'test', 'orchestrate'] as const
const lastStep = steps.length - 1
function SceneLoading() {
  return (
    <div className="aspect-video w-full rounded-xl bg-background-section @max-[480px]:hidden" />
  )
}

const loadTestScene = () => import('./external-agent-guide-test-scene')
const loadOrchestrateScene = () => import('./external-agent-guide-orchestrate-scene')
const ExternalAgentGuideConnectScene = dynamic(
  () =>
    import('./external-agent-guide-connect-scene').then((m) => m.ExternalAgentGuideConnectScene),
  { ssr: false, loading: SceneLoading },
)
const ExternalAgentGuideTestScene = dynamic(
  () => loadTestScene().then((m) => m.ExternalAgentGuideTestScene),
  { ssr: false, loading: SceneLoading },
)
const ExternalAgentGuideOrchestrateScene = dynamic(
  () => loadOrchestrateScene().then((m) => m.ExternalAgentGuideOrchestrateScene),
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
  /** Whether closing returns focus to the opener; false while handing off to another dialog. */
  finalFocus: DialogContentProps['finalFocus']
}

export function ExternalAgentGuideDialogContent({
  finalFocus,
  ...props
}: ExternalAgentGuideDialogContentProps) {
  const primaryRef = useRef<HTMLButtonElement>(null)

  return (
    <DialogContent className="w-145" initialFocus={primaryRef} finalFocus={finalFocus}>
      <GuideSession {...props} primaryRef={primaryRef} />
    </DialogContent>
  )
}

function GuideSession({
  entryPoint,
  connection,
  onConnect,
  onClose,
  primaryRef,
}: Omit<ExternalAgentGuideDialogContentProps, 'finalFocus'> & {
  primaryRef: RefObject<HTMLButtonElement | null>
}) {
  const { t } = useTranslation(['agentRoster', 'common'])
  const [step, setStep] = useState(0)
  const [playback, setPlayback] = useState<ExternalAgentGuidePlayback>('auto')
  const track = useExternalAgentGuideTracking()
  const onSessionStart = useEffectEvent(() => {
    track({ action: 'opened', entry_point: entryPoint })
    track({ action: 'step_viewed', step: 1 })
  })
  const completedRef = useRef(false)
  const onSessionEnd = useEffectEvent(() => {
    if (!completedRef.current) track({ action: 'skipped', step: step + 1 })
  })
  const atLastStep = step === lastStep

  useEffect(() => {
    onSessionStart()
    void loadTestScene()
    void loadOrchestrateScene()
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
    track({ action: 'cta_clicked', cta: connection === 'available' ? 'connect' : 'dismiss' })
    track({ action: 'completed' })
    completedRef.current = true
    if (connection === 'available') onConnect()
    else onClose()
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
          <StepStack step={step} as="div" className="mt-1.5">
            {(key) =>
              key === 'connect' ? (
                <SampleAgentPopover />
              ) : key === 'orchestrate' && connection === 'admin_required' ? (
                <p className="system-xs-regular text-text-secondary">
                  {t(($) => $['external.guide.adminRequired'])}
                </p>
              ) : key === 'orchestrate' && connection === 'execution_disabled' ? (
                <p className="system-xs-regular text-text-secondary">
                  {t(($) => $['external.api.executionDisabled'])}
                </p>
              ) : null
            }
          </StepStack>
        </div>
        <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </DialogHeader>
      <DialogBody className="@container">
        {step === 0 && (
          <ExternalAgentGuideConnectScene playback={playback} onPlaybackChange={setPlayback} />
        )}
        {step === 1 && (
          <ExternalAgentGuideTestScene playback={playback} onPlaybackChange={setPlayback} />
        )}
        {step === 2 && (
          <ExternalAgentGuideOrchestrateScene playback={playback} onPlaybackChange={setPlayback} />
        )}
      </DialogBody>
      <DialogFooter>
        <Button variant="secondary" onClick={() => (step === 0 ? onClose() : goTo(step - 1))}>
          {step === 0
            ? t(($) => $['operation.skip'], { ns: 'common' })
            : t(($) => $['operation.back'], { ns: 'common' })}
        </Button>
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
  className,
  children,
}: {
  step: number
  as?: 'span' | 'div'
  className?: string
  children: (key: GuideStepKey) => ReactNode
}) {
  return (
    <Cell className={cn('grid', className)}>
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

function SampleAgentPopover() {
  const { t } = useTranslation(['agentRoster'])
  const track = useExternalAgentGuideTracking()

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
              <InputGroupInput value={sampleAgent.endpoint} readOnly />
              <InputGroupAddon align="inline-end">
                <CopyFeedback
                  content={sampleAgent.endpoint}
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
