'use client'

import type {
  ExternalAgentGuideAnalytics,
  ExternalAgentGuideEntryPoint,
  ExternalAgentGuideStep,
} from '@/features/agent-v2/external-agent/guide-analytics'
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
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'
import { useEffect, useEffectEvent, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { CopyFeedback } from '@/app/components/base/copy-feedback'
import { TextLink } from '@/app/components/base/text-link'
import { EXTERNAL_AGENT_GUIDE_LAST_STEP } from '@/features/agent-v2/external-agent/guide-analytics'
import Link from '@/next/link'
import { externalAgentGuideResources } from './external-agent-guide-resources'

const steps = [
  { key: 'connect', icon: 'i-ri-links-line' },
  { key: 'test', icon: 'i-ri-play-circle-line' },
  { key: 'orchestrate', icon: 'i-ri-flow-chart' },
] as const

type ExternalAgentGuideDialogContentProps = {
  entryPoint: ExternalAgentGuideEntryPoint
  analytics: ExternalAgentGuideAnalytics
  canManage: boolean
  canConnect: boolean
  executionDisabled: boolean
  canBrowseTemplates: boolean
  onConnect: () => void
  onClose: () => void
}

export function ExternalAgentGuideDialogContent({
  entryPoint,
  analytics,
  canManage,
  canConnect,
  executionDisabled,
  canBrowseTemplates,
  onConnect,
  onClose,
}: ExternalAgentGuideDialogContentProps) {
  const { t } = useTranslation(['agentRoster', 'common'])
  const [step, setStep] = useState<ExternalAgentGuideStep>(1)
  const primaryRef = useRef<HTMLButtonElement>(null)
  const trackOpened = useEffectEvent(() => analytics.trackOpened(entryPoint))
  const current = steps[step - 1]!
  const lastStep = step === EXTERNAL_AGENT_GUIDE_LAST_STEP
  const quickStartUrl = externalAgentGuideResources.quickStartUrl

  useEffect(() => {
    trackOpened()
  }, [])

  function goTo(next: ExternalAgentGuideStep) {
    setStep(next)
    analytics.trackStep(next)
  }

  function handlePrimary() {
    if (!lastStep) {
      goTo((step + 1) as ExternalAgentGuideStep)
      return
    }
    if (canConnect) {
      analytics.trackCta('connect')
      onConnect()
    } else {
      analytics.trackCta('dismiss')
      onClose()
    }
  }

  return (
    <DialogContent className="w-145" initialFocus={primaryRef}>
      <DialogHeader>
        <div aria-live="polite" className="flex flex-col gap-1">
          <div className="flex items-center gap-2">
            <div aria-hidden className="flex items-center gap-1">
              {steps.map((item, index) => (
                <span
                  key={item.key}
                  className={cn(
                    'h-1 rounded-full transition-[width,background-color] motion-reduce:transition-none',
                    index + 1 === step ? 'w-4 bg-state-accent-solid' : 'w-1 bg-divider-regular',
                  )}
                />
              ))}
            </div>
            <p className="system-xs-medium text-text-accent">
              {t(($) => $['external.guide.step'], {
                current: step,
                total: EXTERNAL_AGENT_GUIDE_LAST_STEP,
              })}
            </p>
          </div>
          <div className="grid">
            {steps.map((item, index) =>
              index + 1 === step ? (
                <div key={item.key} className="col-start-1 row-start-1 flex flex-col gap-1">
                  <DialogTitle>{t(($) => $[`external.guide.${item.key}.title`])}</DialogTitle>
                  <DialogDescription>
                    {t(($) => $[`external.guide.${item.key}.description`])}
                  </DialogDescription>
                </div>
              ) : (
                <div
                  key={item.key}
                  aria-hidden
                  className="invisible col-start-1 row-start-1 flex flex-col gap-1"
                >
                  <p className="title-2xl-semi-bold wrap-break-word">
                    {t(($) => $[`external.guide.${item.key}.title`])}
                  </p>
                  <p className="system-xs-regular wrap-break-word">
                    {t(($) => $[`external.guide.${item.key}.description`])}
                  </p>
                </div>
              ),
            )}
          </div>
        </div>
        <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </DialogHeader>
      <DialogBody className="flex flex-col gap-3">
        <GuideMedia step={step} icon={current.icon} />
        <div className="grid">
          {steps.map((item, index) => (
            <div
              key={item.key}
              aria-hidden={index + 1 !== step || undefined}
              inert={index + 1 !== step}
              className={cn(
                'col-start-1 row-start-1 flex flex-col gap-3',
                index + 1 !== step && 'invisible',
              )}
            >
              {index === 0 && <SampleAgentPopover analytics={analytics} />}
              {index + 1 === EXTERNAL_AGENT_GUIDE_LAST_STEP && (
                <>
                  {canBrowseTemplates && (
                    <p className="system-xs-regular text-text-tertiary">
                      {t(($) => $['external.guide.templateHint'])}
                    </p>
                  )}
                  {!canManage && (
                    <p className="system-xs-regular text-text-tertiary">
                      {t(($) => $['external.guide.adminRequired'])}
                    </p>
                  )}
                  {canManage && executionDisabled && (
                    <p className="system-xs-regular text-text-tertiary">
                      {t(($) => $['external.api.executionDisabled'])}
                    </p>
                  )}
                  {quickStartUrl && (
                    <TextLink
                      href={quickStartUrl}
                      target="_blank"
                      onClick={() => analytics.trackCta('quick_start')}
                      className="self-start system-xs-medium"
                    >
                      {t(($) => $['external.guide.quickStart'])}
                    </TextLink>
                  )}
                </>
              )}
            </div>
          ))}
        </div>
      </DialogBody>
      <DialogFooter>
        <Button
          variant="secondary"
          onClick={() => (step === 1 ? onClose() : goTo((step - 1) as ExternalAgentGuideStep))}
        >
          {step === 1
            ? t(($) => $['operation.skip'], { ns: 'common' })
            : t(($) => $['operation.back'], { ns: 'common' })}
        </Button>
        {lastStep && canBrowseTemplates && (
          <Link
            href="/apps?create=template"
            className={buttonVariants({ variant: 'secondary' })}
            onClick={() => {
              analytics.trackCta('templates')
              onClose()
            }}
          >
            {t(($) => $['external.guide.browseTemplates'])}
          </Link>
        )}
        <Button ref={primaryRef} variant="primary" onClick={handlePrimary}>
          {!lastStep
            ? t(($) => $['external.guide.next'])
            : canConnect
              ? t(($) => $['external.connect'])
              : t(($) => $['external.guide.gotIt'])}
        </Button>
      </DialogFooter>
    </DialogContent>
  )
}

function GuideMedia({ step, icon }: { step: ExternalAgentGuideStep; icon: string }) {
  const media = externalAgentGuideResources.media[step - 1]
  const reducedMotion = useMediaQuery('(prefers-reduced-motion: reduce)', {})
  const frameClassName =
    'aspect-video w-full overflow-hidden rounded-xl border-[0.5px] border-divider-subtle bg-background-section-burn'

  if (!media) {
    return (
      <div aria-hidden className={cn(frameClassName, 'flex items-center justify-center')}>
        <span className="flex size-14 items-center justify-center rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-xs">
          <span className={cn(icon, 'size-6 text-text-accent')} />
        </span>
      </div>
    )
  }

  if (reducedMotion) {
    return (
      <img aria-hidden alt="" src={media.poster} className={cn(frameClassName, 'object-cover')} />
    )
  }

  return (
    <video
      key={step}
      aria-hidden
      autoPlay
      loop
      muted
      playsInline
      poster={media.poster}
      className={cn(frameClassName, 'object-cover')}
    >
      <source src={media.webm} type="video/webm" />
      <source src={media.mp4} type="video/mp4" />
    </video>
  )
}

function SampleAgentPopover({ analytics }: { analytics: ExternalAgentGuideAnalytics }) {
  const { t } = useTranslation(['agentRoster'])
  const endpoint = externalAgentGuideResources.sampleEndpoint

  return (
    <Popover
      onOpenChange={(open) => {
        if (open) analytics.trackSandboxOpened()
      }}
    >
      <PopoverTrigger
        openOnHover
        delay={150}
        className="inline-flex items-center gap-1 self-start rounded-md system-xs-regular text-text-tertiary hover:text-text-secondary data-popup-open:text-text-secondary"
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
        <dl className="mt-3 flex flex-col gap-2">
          <div className="flex flex-col gap-1">
            <dt className="system-xs-medium text-text-secondary">
              {t(($) => $['external.connection.endpoint'])}
            </dt>
            <dd className="flex items-center gap-1 rounded-lg bg-components-input-bg-normal py-1 ps-2 pe-1">
              <code className="min-w-0 flex-1 system-xs-regular break-all text-text-secondary">
                {endpoint}
              </code>
              <CopyFeedback
                content={endpoint}
                copyLabel={t(($) => $['external.guide.sample.copy'])}
                onClick={analytics.trackSandboxCopied}
              />
            </dd>
          </div>
          <div className="flex items-center justify-between gap-2">
            <dt className="system-xs-medium text-text-secondary">
              {t(($) => $['external.connection.authentication'])}
            </dt>
            <dd className="system-xs-regular text-text-tertiary">
              {t(($) => $['external.connection.none'])}
            </dd>
          </div>
        </dl>
      </PopoverContent>
    </Popover>
  )
}
