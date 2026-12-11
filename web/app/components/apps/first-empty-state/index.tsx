'use client'

import type { RecommendedAppResponse } from '@dify/contracts/api/console/explore/types.gen'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import LearnDify from '@/app/components/explore/learn-dify'
import { MAIN_NAV_APP_CARD_GRID_CLASS_NAME } from '@/app/components/main-nav/app-card-grid'
import { STEP_BY_STEP_TOUR_TARGETS } from '@/app/components/step-by-step-tour/target-registry'
import { AppCreationFlow } from '@/features/app-creation/entry'
import FirstEmptyActionCard from './action-card'

const EMPTY_PLACEHOLDER_CARD_IDS = Array.from(
  { length: 16 },
  (_, index) => `placeholder-card-${index}`,
)

type Props = {
  isBuilderEnabled: boolean
  onCreateBlank: () => void
  onCreateLearnDify?: (app: RecommendedAppResponse) => void
  onCreateTemplate: () => void
  onImportDSL: () => void
  onTryLearnDify?: (app: RecommendedAppResponse) => void
  showLearnDify: boolean
}

type EmptyActionsProps = Pick<Props, 'onCreateTemplate' | 'onImportDSL'>

function LegacyEmptyActions({
  onCreateBlank,
  onCreateTemplate,
  onImportDSL,
}: EmptyActionsProps & Pick<Props, 'onCreateBlank'>) {
  const { t } = useTranslation(['app'])

  return (
    <div className="flex w-full flex-col gap-2">
      <div className="flex flex-col gap-2">
        <FirstEmptyActionCard
          description={t(($) => $['firstEmpty.templateDescription'], { ns: 'app' })}
          icon={<span aria-hidden className="i-ri-function-add-line size-4" />}
          onClick={onCreateTemplate}
          stepByStepTourTarget={STEP_BY_STEP_TOUR_TARGETS.studioEmptyTemplate}
          title={t(($) => $['newApp.startFromTemplate'], { ns: 'app' })}
          visualStyle="list"
        />
        <FirstEmptyActionCard
          description={t(($) => $['firstEmpty.blankDescription'], { ns: 'app' })}
          icon={<span aria-hidden className="i-ri-add-box-line size-4" />}
          onClick={onCreateBlank}
          stepByStepTourTarget={STEP_BY_STEP_TOUR_TARGETS.studioEmptyBlank}
          title={t(($) => $['newApp.startFromBlank'], { ns: 'app' })}
          visualStyle="list"
        />
      </div>
      <div className="flex items-center gap-2 text-text-tertiary">
        <div className="h-px min-w-0 flex-1 bg-linear-to-r from-background-body/0 to-divider-regular" />
        <span className="system-xs-medium-uppercase uppercase">
          {t(($) => $['firstEmpty.or'], { ns: 'app' })}
        </span>
        <div className="h-px min-w-0 flex-1 bg-linear-to-r from-divider-regular to-background-body/0" />
      </div>
      <FirstEmptyActionCard
        description={t(($) => $['firstEmpty.importDescription'], { ns: 'app' })}
        icon={<span aria-hidden className="i-ri-file-upload-line size-4" />}
        onClick={onImportDSL}
        stepByStepTourTarget={STEP_BY_STEP_TOUR_TARGETS.studioEmptyDSL}
        title={t(($) => $.importApp, { ns: 'app' })}
        visualStyle="list"
      />
    </div>
  )
}

function BuilderEmptyActions({ onCreateTemplate, onImportDSL }: EmptyActionsProps) {
  const { t } = useTranslation(['app'])
  const [moreTypesExpanded, setMoreTypesExpanded] = useState(false)
  const moreTypesId = useId()

  return (
    <AppCreationFlow onCreateTemplate={onCreateTemplate}>
      {({ onSelectType, disabled, loading, error }) => (
        <div className="flex w-full flex-col gap-4 rounded-xl p-2">
          <div className="flex flex-col gap-1">
            <FirstEmptyActionCard
              description={t(($) => $['firstEmpty.builder.templateDescription'], { ns: 'app' })}
              icon={<span aria-hidden className="i-ri-function-line size-4" />}
              onClick={onCreateTemplate}
              stepByStepTourTarget={STEP_BY_STEP_TOUR_TARGETS.studioEmptyTemplate}
              title={t(($) => $['newApp.menu.startFromTemplate'], { ns: 'app' })}
              visualStyle="list"
              className="rounded-lg shadow-none"
            />
            <FirstEmptyActionCard
              description={t(($) => $['firstEmpty.builder.importDescription'], { ns: 'app' })}
              icon={<span aria-hidden className="i-ri-file-upload-line size-4" />}
              onClick={onImportDSL}
              stepByStepTourTarget={STEP_BY_STEP_TOUR_TARGETS.studioEmptyDSL}
              title={t(($) => $['firstEmpty.importTitle'], { ns: 'app' })}
              visualStyle="list"
              className="rounded-lg shadow-none"
            />
          </div>
          <div className="flex items-center gap-2 text-text-tertiary">
            <span
              aria-hidden
              className="h-px min-w-0 flex-1 bg-linear-to-r from-transparent to-divider-regular rtl:bg-linear-to-l"
            />
            <span className="system-xs-medium-uppercase">
              {t(($) => $['firstEmpty.or'], { ns: 'app' })}
            </span>
            <span
              aria-hidden
              className="h-px min-w-0 flex-1 bg-linear-to-l from-transparent to-divider-regular rtl:bg-linear-to-r"
            />
          </div>
          <div className="flex flex-col gap-2">
            <div className="flex gap-2">
              <FirstEmptyActionCard
                description={t(($) => $['firstEmpty.workflowDescription'], { ns: 'app' })}
                icon={<span aria-hidden className="i-ri-exchange-2-line size-4" />}
                onClick={() => onSelectType('workflow')}
                stepByStepTourTarget={STEP_BY_STEP_TOUR_TARGETS.studioEmptyWorkflow}
                title={t(($) => $['types.workflow'], { ns: 'app' })}
                visualStyle="list"
                className="w-0 min-w-0 flex-1 rounded-lg shadow-none"
              />
              <FirstEmptyActionCard
                description={t(($) => $['firstEmpty.chatflowDescription'], { ns: 'app' })}
                icon={
                  <span aria-hidden className="i-custom-vender-line-app-types-chatflow size-4" />
                }
                onClick={() => onSelectType('advanced-chat')}
                title={t(($) => $['types.advanced'], { ns: 'app' })}
                visualStyle="list"
                className="w-0 min-w-0 flex-1 rounded-lg shadow-none"
              />
            </div>
            <div>
              <button
                type="button"
                aria-controls={moreTypesId}
                aria-expanded={moreTypesExpanded}
                className="flex h-6 w-full items-center gap-1 rounded-lg py-1 text-start system-xs-medium-uppercase text-text-tertiary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                onClick={() => setMoreTypesExpanded((value) => !value)}
              >
                <span
                  aria-hidden
                  className={cn(
                    'i-ri-arrow-right-s-line size-4 transition-transform motion-reduce:transition-none [&:dir(rtl)]:-scale-x-100',
                    moreTypesExpanded && 'rotate-90 [&:dir(rtl)]:-rotate-90',
                  )}
                />
                {t(($) => $['newApp.menu.moreTypes'], { ns: 'app' })}
              </button>
              <div
                id={moreTypesId}
                className={cn('mt-0.5 flex gap-1', !moreTypesExpanded && 'invisible')}
              >
                <Button
                  variant="tertiary"
                  className="min-w-0 flex-1 gap-0.5 bg-components-button-secondary-bg px-3 text-text-secondary"
                  disabled={disabled || loading}
                  onClick={() => onSelectType('agent-chat')}
                >
                  <span
                    aria-hidden
                    className="i-custom-vender-line-app-types-agent-sparkle size-4 shrink-0 text-text-tertiary"
                  />
                  {t(($) => $['types.agent'], { ns: 'app' })}
                </Button>
                <Button
                  variant="tertiary"
                  className="min-w-0 flex-1 gap-0.5 bg-components-button-secondary-bg px-3 text-text-secondary"
                  disabled={disabled || loading}
                  onClick={() => onSelectType('completion')}
                >
                  <span
                    aria-hidden
                    className="i-custom-vender-line-app-types-text-generator size-4 shrink-0 text-text-tertiary"
                  />
                  {t(($) => $['newApp.completeApp'], { ns: 'app' })}
                </Button>
                <Button
                  variant="tertiary"
                  className="min-w-0 flex-1 gap-0.5 bg-components-button-secondary-bg px-3 text-text-secondary"
                  disabled={disabled || loading}
                  onClick={() => onSelectType('chat')}
                >
                  <span
                    aria-hidden
                    className="i-custom-vender-line-app-types-chatbot size-4 shrink-0 text-text-tertiary"
                  />
                  {t(($) => $['types.chatbot'], { ns: 'app' })}
                </Button>
              </div>
            </div>
          </div>
          {error && (
            <p role="alert" className="system-sm-regular text-text-destructive">
              {error}
            </p>
          )}
        </div>
      )}
    </AppCreationFlow>
  )
}

function FirstEmptyState({
  isBuilderEnabled,
  onCreateBlank,
  onCreateLearnDify,
  onCreateTemplate,
  onImportDSL,
  onTryLearnDify,
  showLearnDify,
}: Props) {
  const { t } = useTranslation(['app'])

  return (
    <div className="flex grow flex-col overflow-hidden">
      <div
        className={cn(
          'relative flex-1 overflow-hidden',
          isBuilderEnabled ? 'min-h-140' : 'min-h-107.5',
        )}
      >
        <div
          className={cn(
            'pointer-events-none absolute inset-x-8 inset-y-2 grid-rows-4 gap-3',
            MAIN_NAV_APP_CARD_GRID_CLASS_NAME,
          )}
        >
          {EMPTY_PLACEHOLDER_CARD_IDS.map((id) => (
            <div key={id} className="rounded-xl bg-background-default-lighter opacity-75" />
          ))}
        </div>
        <div className="pointer-events-none absolute inset-0 bg-linear-to-b from-background-body/0 to-background-body" />
        <section
          className="absolute inset-0 flex items-center justify-center overflow-hidden p-2"
          aria-labelledby="apps-first-empty-title"
        >
          <div className="flex w-full max-w-130 flex-col items-center gap-6">
            <div className="flex flex-col items-center gap-3">
              <div className="flex size-14 items-center justify-center rounded-[10px]">
                <div className="flex size-full min-w-px items-center justify-center overflow-hidden rounded-xl border border-dashed border-divider-regular bg-components-card-bg p-1 backdrop-blur-md">
                  <span aria-hidden className="i-ri-robot-2-line size-6 text-text-tertiary" />
                </div>
              </div>
              <h2
                id="apps-first-empty-title"
                className={
                  isBuilderEnabled
                    ? 'system-xl-medium text-text-secondary'
                    : 'system-sm-regular text-text-tertiary'
                }
              >
                {isBuilderEnabled
                  ? t(($) => $['firstEmpty.builder.title'], { ns: 'app' })
                  : t(($) => $['firstEmpty.title'], { ns: 'app' })}
              </h2>
            </div>
            {isBuilderEnabled ? (
              <BuilderEmptyActions onCreateTemplate={onCreateTemplate} onImportDSL={onImportDSL} />
            ) : (
              <LegacyEmptyActions
                onCreateBlank={onCreateBlank}
                onCreateTemplate={onCreateTemplate}
                onImportDSL={onImportDSL}
              />
            )}
          </div>
        </section>
      </div>
      {showLearnDify && (
        <div data-step-by-step-tour-target={STEP_BY_STEP_TOUR_TARGETS.studioEmptyLearnDify}>
          <LearnDify
            canCreate
            className="px-4 pt-2 pb-0 [&_div.grid]:gap-3 [&>div]:mx-0 [&>div]:rounded-t-2xl [&>div]:rounded-b-none [&>div]:px-5 [&>div]:pt-4 [&>div]:pb-5"
            dismissible={false}
            itemLimit={4}
            onCreate={onCreateLearnDify}
            onTry={onTryLearnDify}
            showDescription
            title={t(($) => $['firstEmpty.learnDifyTitle'], { ns: 'app' })}
          />
        </div>
      )}
    </div>
  )
}

export default FirstEmptyState
