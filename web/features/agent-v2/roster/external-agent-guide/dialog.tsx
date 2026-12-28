'use client'

import type { DialogContentProps } from '@langgenius/dify-ui/dialog'
import type { ComponentType } from 'react'
import type { ExternalAgentGuideEntryPoint } from './analytics'
import type { GuideSceneProps } from '@/app/components/base/quick-guide/scene-frame'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { Input } from '@langgenius/dify-ui/input'
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
} from '@langgenius/dify-ui/input-group'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import dynamic from 'next/dynamic'
import { useTranslation } from 'react-i18next'
import { CopyFeedback } from '@/app/components/base/copy-feedback'
import { QuickGuideDialogContent } from '@/app/components/base/quick-guide/dialog'
import { useExternalAgentGuideTracking } from './analytics'
import { sampleAgent } from './sample'

const steps = ['connect', 'test', 'orchestrate'] as const
function SceneLoading() {
  return (
    <div className="aspect-video w-full rounded-xl bg-background-section @max-[480px]:hidden" />
  )
}

type GuideStepKey = (typeof steps)[number]

const sceneLoaders = {
  connect: () => import('./connect-scene').then((m) => m.ExternalAgentGuideConnectScene),
  test: () => import('./test-scene').then((m) => m.ExternalAgentGuideTestScene),
  orchestrate: () =>
    import('./orchestrate-scene').then((m) => m.ExternalAgentGuideOrchestrateScene),
} satisfies Record<GuideStepKey, () => Promise<ComponentType<GuideSceneProps>>>
const scenes = {
  connect: dynamic(sceneLoaders.connect, { ssr: false, loading: SceneLoading }),
  test: dynamic(sceneLoaders.test, { ssr: false, loading: SceneLoading }),
  orchestrate: dynamic(sceneLoaders.orchestrate, { ssr: false, loading: SceneLoading }),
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
  entryPoint,
  connection,
  onConnect,
  onClose,
  finalFocus,
}: ExternalAgentGuideDialogContentProps) {
  const { t } = useTranslation(['agentRoster'])
  const track = useExternalAgentGuideTracking()

  function handleStart() {
    track({ action: 'opened', entry_point: entryPoint })
    for (const load of Object.values(sceneLoaders)) void load()
  }

  function handleFinish() {
    track({ action: 'cta_clicked', cta: connection === 'available' ? 'connect' : 'dismiss' })
    track({ action: 'completed' })
    if (connection === 'available') onConnect()
    else onClose()
  }

  const labels = {
    endpoint: t(($) => $['external.connection.endpoint']),
    overview: t(($) => $['external.overview.title']),
    test: t(($) => $['external.overview.test']),
    examples: t(($) => $['external.overview.examples']),
    external: t(($) => $['roster.nodeSelector.tabs.external']),
  }
  const connectionNote =
    connection === 'admin_required'
      ? t(($) => $['external.guide.adminRequired'])
      : connection === 'execution_disabled'
        ? t(($) => $['external.api.executionDisabled'])
        : null

  return (
    <QuickGuideDialogContent
      finalFocus={finalFocus}
      steps={steps.map((id) => ({
        id,
        title: t(($) => $[`external.guide.${id}.title`]),
        description: t(($) => $[`external.guide.${id}.description`], labels),
        extra:
          id === 'connect' ? (
            <SampleAgentPopover />
          ) : id === 'orchestrate' && connectionNote ? (
            <p className="system-xs-regular text-text-secondary">{connectionNote}</p>
          ) : null,
      }))}
      stepLabel={(current, total) => t(($) => $['external.guide.step'], { current, total })}
      nextLabel={t(($) => $['external.guide.next'])}
      finishLabel={
        connection === 'available'
          ? t(($) => $['external.connect'])
          : t(($) => $['external.guide.gotIt'])
      }
      playLabel={t(($) => $['external.guide.demo.play'])}
      pauseLabel={t(($) => $['external.guide.demo.pause'])}
      onStart={handleStart}
      onStepView={(step) => track({ action: 'step_viewed', step })}
      onSkip={(step) => track({ action: 'skipped', step })}
      onClose={onClose}
      onFinish={handleFinish}
    >
      {(id, props) => {
        const Scene = scenes[id]
        return <Scene {...props} />
      }}
    </QuickGuideDialogContent>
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
