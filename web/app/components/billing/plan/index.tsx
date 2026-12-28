import { useSuspenseQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { UsageInfo } from '@/app/components/billing/usage-info'
import { ExtensionSlot } from '@/extensions/slot'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import { getAppRunsQuota, getCountQuota, getTriggerEventsQuota } from '../quota'
import UpgradeBtn from '../upgrade-btn'
import { VectorSpaceInfo } from '../usage-info/vector-space-info'
import Professional from './assets/professional'
import Sandbox from './assets/sandbox'
import Team from './assets/team'
import { PlanLimitCards } from './plan-limit-cards'

type Props = {
  loc: string
}

export function PlanLoading() {
  return (
    <LoadingPlaceholder className="rounded-2xl border-[0.5px] border-effects-highlight-lightmode-off bg-background-section-burn" />
  )
}

export function PlanComp({ loc }: Props) {
  const { t } = useTranslation(['billing'])
  const { data: deploymentEdition } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition,
  })
  const isCloudEdition = deploymentEdition === 'CLOUD'
  const { data: features } = useSuspenseQuery(consoleQuery.features.get.queryOptions())
  const type = features.billing.subscription.plan

  return (
    <div className="@container/plan relative min-w-0 rounded-2xl border-[0.5px] border-effects-highlight-lightmode-off bg-background-section-burn">
      <div className="p-6 pb-2">
        {type === 'sandbox' && <Sandbox />}
        {type === 'professional' && <Professional />}
        {type === 'team' && <Team />}
        <div className="mt-1 flex flex-col items-start gap-y-3 @min-[28rem]/plan:flex-row @min-[28rem]/plan:flex-wrap @min-[28rem]/plan:items-center">
          <div className="max-w-full min-w-0 grow @min-[28rem]/plan:basis-52">
            <div className="mb-1 flex items-center gap-1">
              <h4 className="system-md-semibold-uppercase wrap-anywhere text-text-primary">
                {t(($) => $[`plans.${type}.name`], { ns: 'billing' })}
              </h4>
            </div>
            <div className="system-xs-regular text-util-colors-gray-gray-600">
              {t(($) => $[`plans.${type}.for`], { ns: 'billing' })}
            </div>
          </div>
          <div className="flex max-w-full shrink-0 flex-wrap items-center gap-1">
            <ExtensionSlot name="billing.plan.actions" />
            {isCloudEdition && (
              <UpgradeBtn
                className="max-w-full shrink-0"
                isPlain={type === 'team'}
                isShort
                loc={loc}
              />
            )}
          </div>
        </div>
      </div>
      {/* Plan detail */}
      <div className="grid auto-rows-[minmax(7rem,auto)] grid-cols-1 content-start gap-1 p-2 @min-[28rem]/plan:grid-cols-2 @min-[42rem]/plan:grid-cols-3">
        <UsageInfo
          iconClassName="i-ri-group-line"
          name={t(($) => $['usagePage.teamMembers'], { ns: 'billing' })}
          quota={getCountQuota(features.members)}
        />
        <UsageInfo
          iconClassName="i-ri-apps-2-line"
          name={t(($) => $['usagePage.buildApps'], { ns: 'billing' })}
          quota={getCountQuota(features.apps)}
        />
        {features.app_runs && (
          <UsageInfo
            iconClassName="i-ri-play-circle-line"
            name={t(($) => $['usagePage.appRuns'], { ns: 'billing' })}
            quota={getAppRunsQuota(features.app_runs)}
            tooltip={t(($) => $['usagePage.appRunsTooltip'], { ns: 'billing' })}
            unlimitedText={t(($) => $['pricing.runs.unlimited'], { ns: 'billing' })}
          />
        )}
        <UsageInfo
          iconClassName="i-ri-book-2-line"
          name={t(($) => $['usagePage.knowledgeDocuments'], { ns: 'billing' })}
          quota={getCountQuota(features.documents_upload_quota)}
        />
        <VectorSpaceInfo isSandboxPlan={type === 'sandbox'} />
        <UsageInfo
          iconClassName="i-ri-file-edit-line"
          name={t(($) => $['usagePage.annotationQuota'], { ns: 'billing' })}
          quota={getCountQuota(features.annotation_quota_limit)}
        />
        <UsageInfo
          iconClassName={'i-custom-vender-workflow-trigger-all'}
          name={t(($) => $['usagePage.triggerEvents'], { ns: 'billing' })}
          quota={getTriggerEventsQuota(features.trigger_event, type)}
          tooltip={t(($) => $['plansCommon.triggerEvents.tooltip'], { ns: 'billing' }) as string}
        />
        {isCloudEdition && <PlanLimitCards plan={type} />}
      </div>
    </div>
  )
}
