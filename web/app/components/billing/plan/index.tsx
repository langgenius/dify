'use client'
import type { EducationStatusResponse } from '@dify/contracts/api/console/account/types.gen'
import { Button, buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { UsageInfo } from '@/app/components/billing/usage-info'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import Link from '@/next/link'
import { consoleQuery } from '@/service/console'
import { formatNumber } from '@/utils/format'
import { ALL_PLANS } from '../config'
import { useEducationDiscount } from '../hooks/use-education-discount'
import { getAppRunsQuota, getCountQuota, getTriggerEventsQuota } from '../quota'
import UpgradeBtn from '../upgrade-btn'
import {
  UsageCard,
  UsageCardHeader,
  UsageCardHelp,
  UsageCardHint,
  UsageCardLabel,
  UsageCardValue,
} from '../usage-info/usage-card'
import { VectorSpaceInfo } from '../usage-info/vector-space-info'
import Professional from './assets/professional'
import Sandbox from './assets/sandbox'
import Team from './assets/team'

type Props = {
  loc: string
}

const selectEducationPlanStatus = ({ allow_refresh, is_student }: EducationStatusResponse) => ({
  isAboutToExpire: allow_refresh,
  isEducationAccount: is_student,
})

export function PlanLoading() {
  return (
    <LoadingPlaceholder className="rounded-2xl border-[0.5px] border-effects-highlight-lightmode-off bg-background-section-burn" />
  )
}

export function PlanComp({ loc }: Props) {
  const { t } = useTranslation(['billing', 'education'])
  const { data: deploymentEdition } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition,
  })
  const isCloudEdition = deploymentEdition === 'CLOUD'
  const isCurrentWorkspaceManager = useAtomValue(isCurrentWorkspaceManagerAtom)
  const { data: features } = useSuspenseQuery(consoleQuery.features.get.queryOptions())
  const {
    data: vectorSpace,
    isPending: isVectorSpacePending,
    isFetched: hasFetchedVectorSpace,
  } = useQuery(consoleQuery.features.vectorSpace.get.queryOptions({ meta: { errorToast: false } }))
  const enableEducationPlan = features.education.enabled
  const { data: educationStatus } = useQuery(
    consoleQuery.account.education.get.queryOptions({
      enabled: enableEducationPlan,
      select: selectEducationPlanStatus,
    }),
  )
  const { isAboutToExpire = false, isEducationAccount = false } = educationStatus ?? {}
  const type = features.billing.subscription.plan
  const planInfo = ALL_PLANS[type]
  const perMinute = t(($) => $['usagePage.perMinute'], { ns: 'billing' })

  const { handleEducationDiscount, isEducationDiscountLoading } = useEducationDiscount()
  if (isVectorSpacePending && !hasFetchedVectorSpace) return <PlanLoading />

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
            {isCloudEdition && enableEducationPlan && (!isEducationAccount || isAboutToExpire) && (
              <Link
                className={cn(
                  buttonVariants({ variant: 'ghost' }),
                  'h-auto min-h-8 max-w-full wrap-anywhere whitespace-normal',
                )}
                href="/education/verify"
              >
                <span className="i-ri-graduation-cap-line size-4 shrink-0" aria-hidden="true" />
                {t(($) => $.toVerified, { ns: 'education' })}
              </Link>
            )}
            {isCloudEdition &&
              enableEducationPlan &&
              isEducationAccount &&
              type === 'sandbox' &&
              isCurrentWorkspaceManager && (
                <Button
                  variant="ghost"
                  className="h-auto min-h-8 max-w-full wrap-anywhere whitespace-normal"
                  onClick={handleEducationDiscount}
                  disabled={isEducationDiscountLoading}
                >
                  <span className="i-ri-graduation-cap-line size-4 shrink-0" aria-hidden="true" />
                  {t(($) => $.useEducationDiscount, { ns: 'education' })}
                  {isEducationDiscountLoading && (
                    <span
                      aria-hidden
                      className="i-custom-public-thought-loading h-3 w-3 animate-spin-slow"
                    />
                  )}
                </Button>
              )}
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
      <div className="grid grid-cols-1 content-start gap-1 p-2 @min-[28rem]/plan:grid-cols-2 @min-[42rem]/plan:grid-cols-3">
        <UsageInfo
          iconClassName="i-ri-apps-2-line"
          name={t(($) => $['usagePage.buildApps'], { ns: 'billing' })}
          quota={getCountQuota(features.apps)}
        />
        <UsageInfo
          iconClassName="i-ri-group-line"
          name={t(($) => $['usagePage.teamMembers'], { ns: 'billing' })}
          quota={getCountQuota(features.members)}
        />
        {features.app_runs && (
          <UsageInfo
            iconClassName="i-ri-play-circle-line"
            name={t(($) => $['usagePage.appRuns'], { ns: 'billing' })}
            quota={getAppRunsQuota(features.app_runs)}
            tooltip={t(($) => $['usagePage.appRunsTooltip'], { ns: 'billing' })}
          />
        )}
        <UsageInfo
          iconClassName="i-ri-book-2-line"
          name={t(($) => $['usagePage.knowledgeDocuments'], { ns: 'billing' })}
          quota={getCountQuota(features.documents_upload_quota)}
        />
        <VectorSpaceInfo isSandboxPlan={type === 'sandbox'} vectorSpace={vectorSpace} />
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
        {isCloudEdition && (
          <>
            <UsageCard iconClassName="i-custom-vender-workflow-api-aggregate">
              <UsageCardHeader>
                <UsageCardLabel>
                  {t(($) => $['usagePage.appRequestRateLimit'], { ns: 'billing' })}
                </UsageCardLabel>
                <UsageCardHelp>
                  {t(($) => $['usagePage.appRequestRateLimitTooltip'], { ns: 'billing' })}
                </UsageCardHelp>
              </UsageCardHeader>
              <UsageCardValue>
                {formatNumber(planInfo.appRequestRateLimit)}
                <UsageCardHint>{perMinute}</UsageCardHint>
              </UsageCardValue>
            </UsageCard>
            <UsageCard iconClassName="i-ri-book-read-line">
              <UsageCardHeader>
                <UsageCardLabel>
                  {t(($) => $['usagePage.knowledgeRequestRateLimit'], { ns: 'billing' })}
                </UsageCardLabel>
              </UsageCardHeader>
              <UsageCardValue>
                {formatNumber(planInfo.documentsRequestQuota)}
                <UsageCardHint>{perMinute}</UsageCardHint>
              </UsageCardValue>
            </UsageCard>
            <UsageCard iconClassName="i-ri-node-tree">
              <UsageCardHeader>
                <UsageCardLabel>
                  {t(($) => $['usagePage.workflowExecutionQueue'], { ns: 'billing' })}
                </UsageCardLabel>
              </UsageCardHeader>
              <UsageCardValue>
                {t(($) => $[`usagePage.workflowExecutionSpeed.${planInfo.workflowExecution}`], {
                  ns: 'billing',
                })}
              </UsageCardValue>
            </UsageCard>
            <UsageCard iconClassName="i-ri-file-settings-line">
              <UsageCardHeader>
                <UsageCardLabel>
                  {t(($) => $['usagePage.documentProcessing'], { ns: 'billing' })}
                </UsageCardLabel>
                <UsageCardHelp>
                  {t(($) => $['usagePage.documentProcessingTooltip'], { ns: 'billing' })}
                </UsageCardHelp>
              </UsageCardHeader>
              <UsageCardValue>
                {t(
                  ($) =>
                    $[
                      `usagePage.documentProcessingPriority.${planInfo.documentProcessingPriority}`
                    ],
                  { ns: 'billing' },
                )}
              </UsageCardValue>
            </UsageCard>
          </>
        )}
      </div>
    </div>
  )
}
