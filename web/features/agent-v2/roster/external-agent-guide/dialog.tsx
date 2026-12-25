import type { DialogContentProps } from '@langgenius/dify-ui/dialog'
import type { ComponentType, ReactNode, RefObject } from 'react'
import type { ExternalAgentGuideEntryPoint } from './analytics'
import type { GuidePlayback } from '@/app/components/base/quick-guide/scene-context'
import type { GuideSceneProps } from '@/app/components/base/quick-guide/scene-frame'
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
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
} from '@langgenius/dify-ui/input-group'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { Skeleton } from '@langgenius/dify-ui/skeleton'
import { lazy, Suspense, useEffect, useEffectEvent, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { CopyFeedback } from '@/app/components/base/copy-feedback'
import { useExternalAgentGuideTracking } from './analytics'
import { sampleAgent } from './sample'

const steps = ['connect', 'test', 'orchestrate'] as const
const lastStep = steps.length - 1
function SceneLoading() {
  return <Skeleton className="aspect-video w-full rounded-xl @max-[480px]:hidden" />
}

type GuideStepKey = (typeof steps)[number]

const sceneLoaders: Record<
  GuideStepKey,
  () => Promise<{ default: ComponentType<GuideSceneProps> }>
> = {
  connect: () =>
    import('./connect-scene').then((m) => ({ default: m.ExternalAgentGuideConnectScene })),
  test: () => import('./test-scene').then((m) => ({ default: m.ExternalAgentGuideTestScene })),
  orchestrate: () =>
    import('./orchestrate-scene').then((m) => ({ default: m.ExternalAgentGuideOrchestrateScene })),
}
const scenes = {
  connect: lazy(sceneLoaders.connect),
  test: lazy(sceneLoaders.test),
  orchestrate: lazy(sceneLoaders.orchestrate),
}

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
  const [playback, setPlayback] = useState<GuidePlayback>('auto')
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
  const Scene = scenes[steps[step] ?? steps[0]]

  useEffect(() => {
    onSessionStart()
    for (const load of Object.values(sceneLoaders)) void load()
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
        <Suspense key={steps[step]} fallback={<SceneLoading />}>
          <Scene
            playback={playback}
            onPlaybackChange={setPlayback}
            playLabel={t(($) => $['external.guide.demo.play'])}
            pauseLabel={t(($) => $['external.guide.demo.pause'])}
          />
        </Suspense>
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
                  render={(props) => <InputGroupButton {...props} />}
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
