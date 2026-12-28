import type { RecommendedAppResponse } from '@dify/contracts/api/console/explore/types.gen'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import { RESOURCE_CARD_GRID_CLASS_NAME } from '@/app/components/base/resource-card/grid'
import LearnDify from '@/app/components/explore/learn-dify'
import { STEP_BY_STEP_TOUR_TARGETS } from '@/app/components/step-by-step-tour/target-registry'
import FirstEmptyActionCard from './action-card'

const EMPTY_PLACEHOLDER_CARD_IDS = Array.from(
  { length: 16 },
  (_, index) => `placeholder-card-${index}`,
)

type Props = {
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

function FirstEmptyState({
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
      <div className="relative min-h-107.5 flex-1 overflow-hidden">
        <div
          className={cn(
            'pointer-events-none absolute inset-x-8 inset-y-2 grid-rows-4 gap-3',
            RESOURCE_CARD_GRID_CLASS_NAME,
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
              <h2 id="apps-first-empty-title" className="system-sm-regular text-text-tertiary">
                {t(($) => $['firstEmpty.title'], { ns: 'app' })}
              </h2>
            </div>
            <LegacyEmptyActions
              onCreateBlank={onCreateBlank}
              onCreateTemplate={onCreateTemplate}
              onImportDSL={onImportDSL}
            />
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
