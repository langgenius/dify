import type { DialogContentProps } from '@langgenius/dify-ui/dialog'
import type { ReactNode, RefObject } from 'react'
import type { GuidePlayback } from './scene-context'
import type { GuideSceneProps } from './scene-frame'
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
import { Skeleton } from '@langgenius/dify-ui/skeleton'
import { Suspense, useEffect, useEffectEvent, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'

export type QuickGuideStep<Key extends string = string> = {
  id: Key
  title: ReactNode
  description: ReactNode
  extra?: ReactNode
}

type GuideSessionProps<Key extends string> = {
  steps: readonly QuickGuideStep<Key>[]
  stepLabel: (current: number, total: number) => string
  nextLabel: string
  finishLabel: string
  playLabel?: string
  pauseLabel?: string
  showOnSmallScreens?: boolean
  onStart?: () => void
  onStepView?: (step: number) => void
  onSkip?: (step: number) => void
  onClose: () => void
  onFinish: () => void
  children: (id: Key, props: GuideSceneProps) => ReactNode
}

type QuickGuideDialogContentProps<Key extends string> = GuideSessionProps<Key> &
  Pick<DialogContentProps, 'className' | 'finalFocus'> & {
    sessionKey?: string
  }

export function QuickGuideDialogContent<Key extends string>({
  className = 'w-145',
  finalFocus,
  sessionKey,
  ...props
}: QuickGuideDialogContentProps<Key>) {
  const primaryRef = useRef<HTMLButtonElement>(null)

  return (
    <DialogContent className={className} initialFocus={primaryRef} finalFocus={finalFocus}>
      <GuideSession key={sessionKey} {...props} primaryRef={primaryRef} />
    </DialogContent>
  )
}

// The portal mounts a fresh session on open. Only the scene remounts between steps.
function GuideSession<Key extends string>({
  steps,
  stepLabel,
  nextLabel,
  finishLabel,
  playLabel,
  pauseLabel,
  showOnSmallScreens,
  onStart,
  onStepView,
  onSkip,
  onClose,
  onFinish,
  primaryRef,
  children,
}: GuideSessionProps<Key> & { primaryRef: RefObject<HTMLButtonElement | null> }) {
  const { t } = useTranslation(['common'])
  const [step, setStep] = useState(0)
  const [playback, setPlayback] = useState<GuidePlayback>('auto')
  const completedRef = useRef(false)
  const onSessionStart = useEffectEvent(() => {
    onStart?.()
    onStepView?.(1)
  })
  const onSessionEnd = useEffectEvent(() => {
    if (!completedRef.current) onSkip?.(step + 1)
  })

  useEffect(() => {
    onSessionStart()
    return () => onSessionEnd()
  }, [])

  const current = steps[step]
  if (!current) return null
  const atLastStep = step === steps.length - 1

  function goTo(next: number) {
    setStep(next)
    onStepView?.(next + 1)
  }

  function handlePrimary() {
    if (!atLastStep) {
      goTo(step + 1)
      return
    }
    completedRef.current = true
    onFinish()
  }

  return (
    <>
      <DialogHeader>
        <div aria-live="polite" className="flex flex-col gap-1">
          <div className="flex items-center gap-2">
            <div aria-hidden className="flex items-center gap-1">
              {steps.map(({ id }, index) => (
                <span
                  key={id}
                  className={cn(
                    'h-1 rounded-full transition-[width,background-color] motion-reduce:transition-none',
                    index === step ? 'w-4 bg-state-accent-solid' : 'w-1 bg-divider-regular',
                  )}
                />
              ))}
            </div>
            <p className="system-xs-medium text-text-accent">{stepLabel(step + 1, steps.length)}</p>
          </div>
          <DialogTitle>
            <StepStack steps={steps} step={step} field="title" />
          </DialogTitle>
          <DialogDescription>
            <StepStack steps={steps} step={step} field="description" />
          </DialogDescription>
          {steps.some(({ extra }) => extra != null) && (
            <StepStack steps={steps} step={step} field="extra" />
          )}
        </div>
        <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'])} />
      </DialogHeader>
      <DialogBody className="@container">
        <Suspense
          key={current.id}
          fallback={
            <Skeleton
              className={cn(
                'aspect-video w-full rounded-xl',
                !showOnSmallScreens && '@max-[480px]:hidden',
              )}
            />
          }
        >
          {children(current.id, {
            playback,
            showOnSmallScreens,
            onPlaybackChange: setPlayback,
            playLabel: playLabel ?? t(($) => $['operation.play']),
            pauseLabel: pauseLabel ?? t(($) => $['operation.pause']),
          })}
        </Suspense>
      </DialogBody>
      <DialogFooter>
        <Button variant="secondary" onClick={() => (step === 0 ? onClose() : goTo(step - 1))}>
          {step === 0 ? t(($) => $['operation.skip']) : t(($) => $['operation.back'])}
        </Button>
        <Button
          ref={primaryRef}
          variant="primary"
          className="h-auto min-h-8 max-w-full py-1.5 whitespace-normal"
          onClick={handlePrimary}
        >
          {atLastStep ? finishLabel : nextLabel}
        </Button>
      </DialogFooter>
    </>
  )
}

// Stack every translation in one grid cell to reserve the tallest step's height.
function StepStack({
  steps,
  step,
  field,
}: {
  steps: readonly QuickGuideStep[]
  step: number
  field: 'title' | 'description' | 'extra'
}) {
  const Cell = field === 'extra' ? 'div' : 'span'
  return (
    <Cell className={cn('grid', field === 'extra' && 'mt-1.5')}>
      {steps.map((item, index) => (
        <Cell
          key={item.id}
          aria-hidden={index !== step || undefined}
          inert={index !== step}
          className={cn('col-start-1 row-start-1', index !== step && 'invisible')}
        >
          {item[field]}
        </Cell>
      ))}
    </Cell>
  )
}
