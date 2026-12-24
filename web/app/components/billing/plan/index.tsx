import type { EducationStatusResponse } from '@dify/contracts/api/console/account/types.gen'
import { Button, buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { useMutation, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { UsageInfo } from '@/app/components/billing/usage-info'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import Link from '@/next/link'
import { consoleQuery } from '@/service/console'
import { hasPermission } from '@/utils/permission'
import { BillingPermission } from '../permissions'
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

const selectEducationPlanStatus = ({
  allow_refresh,
  can_redeem_discount,
  is_student,
}: EducationStatusResponse) => ({
  isAboutToExpire: allow_refresh,
  canRedeemEducationDiscount: can_redeem_discount,
  isEducationAccount: is_student,
})

export function PlanLoading() {
  return (
    <LoadingPlaceholder className="rounded-2xl border-[0.5px] border-effects-highlight-lightmode-off bg-background-section-burn" />
  )
}

export function PlanComp({ loc }: Props) {
  const { t } = useTranslation(['billing', 'education'])
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const isCloudEdition = systemFeatures.deployment_edition === 'CLOUD'
  const isRbacEnabled = systemFeatures.rbac_enabled
  const isCurrentWorkspaceManager = useAtomValue(isCurrentWorkspaceManagerAtom)
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const canChangePlan = isRbacEnabled
    ? hasPermission(workspacePermissionKeys, BillingPermission.Manage)
    : isCurrentWorkspaceManager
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
  const {
    isAboutToExpire = false,
    canRedeemEducationDiscount = false,
    isEducationAccount = false,
  } = educationStatus ?? {}
  const type = features.billing.subscription.plan

  const educationCheckout = useMutation(
    consoleQuery.billing.subscription.get.mutationOptions({
      onSuccess: ({ url }) => {
        window.location.href = url
      },
    }),
  )
  const isEducationDiscountLoading = educationCheckout.isPending || educationCheckout.isSuccess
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
              canRedeemEducationDiscount &&
              type === 'sandbox' &&
              canChangePlan && (
                <Button
                  variant="ghost"
                  className="h-auto min-h-8 max-w-full wrap-anywhere whitespace-normal"
                  onClick={() =>
                    educationCheckout.mutate({ query: { plan: 'professional', interval: 'year' } })
                  }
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
        {isCloudEdition && <PlanLimitCards plan={type} />}
      </div>
    </div>
  )
}
