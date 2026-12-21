import type {
  GetFeaturesResponse,
  VectorSpaceLimitationModel,
} from '@dify/contracts/api/console/features/types.gen'
import type { BillingQuota } from '../quota'
import type { UsageKind } from '../usage-demo'
import { Badge } from '@langgenius/dify-ui/badge'
import {
  Drawer,
  DrawerBackdrop,
  DrawerClose,
  DrawerContent,
  DrawerPopup,
  DrawerPortal,
  DrawerTitle,
  DrawerTrigger,
  DrawerViewport,
} from '@langgenius/dify-ui/drawer'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { lazy, Suspense } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { getAppRunsQuota, getCountQuota, getTriggerEventsQuota } from '../quota'
import { UsageInfo } from '../usage-info'
import { VectorSpaceInfo } from '../usage-info/vector-space-info'

const UsageDemo = lazy(() => import('../usage-demo'))

type Props = {
  features: GetFeaturesResponse
  vectorSpace: VectorSpaceLimitationModel | undefined
  isCloudEdition: boolean
}

type Card =
  | { kind: 'vectorSpace'; iconClassName: string }
  | {
      kind: Exclude<UsageKind, 'vectorSpace'>
      iconClassName: string
      quota: BillingQuota
      tooltip?: string
      unlimitedText?: string
    }

type Detail = { kind: UsageKind; name: string; iconClassName: string }

export function PlanUsageCards({ features, vectorSpace, isCloudEdition }: Props) {
  const { t } = useTranslation(['billing', 'common'])
  const plan = features.billing.subscription.plan
  const cards: (Card | undefined)[] = [
    {
      kind: 'teamMembers',
      iconClassName: 'i-ri-group-line',
      quota: getCountQuota(features.members),
    },
    { kind: 'buildApps', iconClassName: 'i-ri-apps-2-line', quota: getCountQuota(features.apps) },
    features.app_runs && {
      kind: 'appRuns',
      iconClassName: 'i-ri-play-circle-line',
      quota: getAppRunsQuota(features.app_runs),
      tooltip: t(($) => $['usagePage.appRunsTooltip'], { ns: 'billing' }),
      unlimitedText: t(($) => $['pricing.runs.unlimited'], { ns: 'billing' }),
    },
    {
      kind: 'knowledgeDocuments',
      iconClassName: 'i-ri-book-2-line',
      quota: getCountQuota(features.documents_upload_quota),
    },
    { kind: 'vectorSpace', iconClassName: 'i-ri-hard-drive-3-line' },
    {
      kind: 'annotationQuota',
      iconClassName: 'i-ri-file-edit-line',
      quota: getCountQuota(features.annotation_quota_limit),
    },
    {
      kind: 'triggerEvents',
      iconClassName: 'i-custom-vender-workflow-trigger-all',
      quota: getTriggerEventsQuota(features.trigger_event, plan),
      tooltip: t(($) => $['plansCommon.triggerEvents.tooltip'], { ns: 'billing' }),
    },
  ]
  const viewDetails = t(($) => $['operation.viewDetails'], { ns: 'common' })
  const entries = cards.map((card) => {
    if (!card) return null
    const { kind, iconClassName } = card
    const name = t(($) => $[`usagePage.${kind}`], { ns: 'billing' })
    const className = isCloudEdition
      ? 'col-start-1 row-start-1 h-full border-[0.5px] border-transparent transition-[background-color,border-color,box-shadow] group-hover/card:border-components-panel-border group-hover/card:bg-components-card-bg-alt group-hover/card:shadow-xs [&_button]:relative [&_button]:z-10'
      : undefined
    const entry =
      card.kind === 'vectorSpace' ? (
        <VectorSpaceInfo
          key={kind}
          className={className}
          isSandboxPlan={plan === 'sandbox'}
          vectorSpace={vectorSpace}
        />
      ) : (
        <UsageInfo
          key={kind}
          className={className}
          name={name}
          iconClassName={iconClassName}
          quota={card.quota}
          tooltip={card.tooltip}
          unlimitedText={card.unlimitedText}
        />
      )
    if (!isCloudEdition) return entry
    return (
      <div key={kind} className="group/card relative grid rounded-lg">
        {entry}
        <DrawerTrigger
          payload={{ kind, name, iconClassName }}
          aria-label={`${viewDetails} · ${name}`}
          className="col-start-1 row-start-1 m-3 inline-flex size-6 items-center justify-center self-start justify-self-end rounded-md text-text-tertiary transition-[background-color,color] group-hover/card:bg-state-accent-hover group-hover/card:text-text-accent after:absolute after:inset-0 after:rounded-lg"
        >
          <span
            aria-hidden
            className="i-ri-arrow-right-s-line size-4 transition-transform group-hover/card:translate-x-0.5"
          />
        </DrawerTrigger>
      </div>
    )
  })

  if (!isCloudEdition) return entries
  return (
    <Drawer<Detail> swipeDirection="right">
      {({ payload }) => (
        <>
          {entries}
          <DrawerPortal>
            <DrawerBackdrop className="fixed bg-background-overlay-alt backdrop-blur-[1px]" />
            <DrawerViewport>
              <DrawerPopup className="shadow-2xl data-[swipe-direction=right]:w-175 data-[swipe-direction=right]:max-w-full max-sm:data-[swipe-direction=right]:rounded-none">
                {payload && (
                  <>
                    <div className="flex shrink-0 items-center gap-2.5 border-b border-divider-regular px-4 py-3.5 sm:px-6">
                      <span
                        aria-hidden
                        className="flex size-8 shrink-0 items-center justify-center rounded-lg border-[0.5px] border-divider-accent bg-state-accent-hover text-text-accent"
                      >
                        <span className={`${payload.iconClassName} size-4.5`} />
                      </span>
                      <div className="flex min-w-0 flex-wrap items-center gap-x-2.5 gap-y-1">
                        <DrawerTitle className="title-xl-semi-bold text-text-primary">
                          {payload.name}
                        </DrawerTitle>
                        <Badge size="sm">DEMO · 2026/12/19</Badge>
                      </div>
                      <DrawerClose
                        render={
                          <IconButton
                            className="ms-auto"
                            aria-label={t(($) => $['operation.close'], { ns: 'common' })}
                            size="lg"
                          >
                            <span aria-hidden className="i-ri-close-line size-5" />
                          </IconButton>
                        }
                      />
                    </div>
                    <DrawerContent className="touch-pan-y gap-4 px-4 pt-4 sm:px-6">
                      <Suspense fallback={<LoadingPlaceholder />}>
                        <UsageDemo kind={payload.kind} name={payload.name} />
                      </Suspense>
                    </DrawerContent>
                  </>
                )}
              </DrawerPopup>
            </DrawerViewport>
          </DrawerPortal>
        </>
      )}
    </Drawer>
  )
}
