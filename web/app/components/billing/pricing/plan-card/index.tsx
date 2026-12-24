import type { GetBillingSubscriptionData } from '@dify/contracts/api/console/billing/types.gen'
import type { CloudPlan } from '@dify/contracts/api/console/features/types.gen'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
  DialogTrigger,
} from '@langgenius/dify-ui/dialog'
import { useMutation } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { rbacEnabledAtom } from '@/features/system-features/state'
import { consoleQuery } from '@/service/console'
import { hasPermission } from '@/utils/permission'
import { ALL_PLANS } from '../../config'
import { BillingPermission } from '../../permissions'
import { CloudPlanFeatures } from './features'
import { RollingPrice } from './rolling-price'

type CloudPlanCardProps = {
  plan: CloudPlan
  billingInterval: GetBillingSubscriptionData['query']['interval']
  billing:
    | {
        currentPlan: CloudPlan
        currentBillingInterval: string
        isEducationDiscountEligible: boolean | undefined
      }
    | undefined
}

export function CloudPlanCard({ plan, billingInterval, billing }: CloudPlanCardProps) {
  const currentPlan = billing?.currentPlan
  const isEducationDiscountEligible = billing?.isEducationDiscountEligible
  const { t } = useTranslation(['billing', 'common', 'education'])
  const isCurrentWorkspaceManager = useAtomValue(isCurrentWorkspaceManagerAtom)
  const isRbacEnabled = useAtomValue(rbacEnabledAtom)
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const canChangePlan = isRbacEnabled
    ? hasPermission(workspacePermissionKeys, BillingPermission.Manage)
    : isCurrentWorkspaceManager
  const canManageBillingPortal = isRbacEnabled
    ? hasPermission(workspacePermissionKeys, BillingPermission.SubscriptionManage)
    : isCurrentWorkspaceManager
  const permissionNoteId = useId()
  const redirectTo = ({ url }: { url: string }) => {
    if (url) window.location.href = url
    else toast.error(t(($) => $['errors.operationFailed'], { ns: 'billing' }))
  }
  const planCheckout = useMutation(
    consoleQuery.billing.subscription.get.mutationOptions({ onSuccess: redirectTo }),
  )
  const educationCheckout = useMutation(
    consoleQuery.billing.subscription.get.mutationOptions({ onSuccess: redirectTo }),
  )
  const billingPortal = useMutation(
    consoleQuery.billing.invoices.get.mutationOptions({ onSuccess: redirectTo }),
  )
  const isBusy = (mutation: { isPending: boolean; data?: { url: string } }) =>
    mutation.isPending || !!mutation.data?.url
  const pendingAction = isBusy(educationCheckout)
    ? 'education'
    : isBusy(planCheckout) || isBusy(billingPortal)
      ? 'plan'
      : null
  const isYearly = billingInterval === 'year'
  const i18nPrefix = `plans.${plan}` as const
  const isFreePlan = plan === 'sandbox'
  const isPrimaryAction =
    (currentPlan === 'sandbox' && plan === 'professional') ||
    ((currentPlan === 'professional' || currentPlan === 'team') && plan === 'team')
  const planInfo = ALL_PLANS[plan]
  const isCurrent = plan === currentPlan
  const isCurrentPaidPlan = isCurrent && !isFreePlan
  const isCurrentSubscription =
    isCurrentPaidPlan && billingInterval === billing?.currentBillingInterval
  const isPlanDisabled =
    !billing || (!isCurrentPaidPlan && planInfo.level <= ALL_PLANS[billing.currentPlan].level)
  const isEligibilityPending = !isCurrentPaidPlan && isEducationDiscountEligible === undefined
  const isEducationDiscountSupportedPlan = plan === 'professional' && isYearly
  const educationOffer = isEducationDiscountEligible && isEducationDiscountSupportedPlan
  const needsEducationNotice =
    isEducationDiscountEligible && !isFreePlan && !isEducationDiscountSupportedPlan
  const needsCycleNotice =
    canChangePlan &&
    isCurrentPaidPlan &&
    (billing?.currentBillingInterval === 'month' || billing?.currentBillingInterval === 'year') &&
    !isCurrentSubscription
  const isPortalAction = isCurrentPaidPlan && !needsCycleNotice
  const canManageBilling = isPortalAction ? canManageBillingPortal : canChangePlan
  const badge = isCurrentSubscription
    ? t(($) => $['plansCommon.currentPlan'], { ns: 'billing' })
    : currentPlan === 'sandbox' && plan === 'professional'
      ? t(($) => $['plansCommon.mostPopular'], { ns: 'billing' })
      : undefined
  const planName = t(($) => $[`${i18nPrefix}.name`], { ns: 'billing' })
  const cycleName = (yearly: boolean) =>
    t(($) => $[yearly ? 'pricing.cycle.annual' : 'pricing.cycle.monthly'], { ns: 'billing' })
  const [confirmationOpen, setConfirmationOpen] = useState(false)

  const showPlanButton =
    !isFreePlan &&
    billing !== undefined &&
    (isCurrentPaidPlan ? canManageBilling : planInfo.level > ALL_PLANS[billing.currentPlan].level)
  const buttonLabel = educationOffer
    ? t(($) => $.useEducationDiscount, { ns: 'education' })
    : isCurrentPaidPlan
      ? t(($) => $['plansCommon.manageSubscription'], { ns: 'billing' })
      : plan === 'team'
        ? t(($) => $['plansCommon.upgradeToTeam'], { ns: 'billing' })
        : t(($) => $['plansCommon.upgradeToProfessional'], { ns: 'billing' })

  const runPlanAction = (action: 'plan' | 'education') => {
    if (pendingAction || isPlanDisabled || plan === 'sandbox') return
    if (action === 'education') {
      if (!canChangePlan) return
      educationCheckout.mutate({ query: { plan: 'professional', interval: 'year' } })
    } else if (isPortalAction) {
      if (!canManageBillingPortal) return
      billingPortal.mutate(undefined)
    } else {
      if (!canChangePlan) return
      planCheckout.mutate({ query: { plan, interval: billingInterval } })
    }
  }
  const planButton = (
    <Button
      data-plan={plan}
      variant="ghost"
      disabled={isPlanDisabled || isEligibilityPending || !canManageBilling}
      focusableWhenDisabled={canManageBilling && !isEligibilityPending ? undefined : true}
      aria-describedby={canManageBilling ? undefined : permissionNoteId}
      loading={!confirmationOpen && pendingAction !== null}
      className={cn(
        'h-auto min-h-15 w-full gap-2 rounded-lg border p-3 text-2xl leading-[30px] font-medium whitespace-normal shadow-none disabled:cursor-default *:aria-hidden:size-5',
        isPrimaryAction
          ? 'border-saas-dify-blue-static bg-saas-dify-blue-static text-white outline-offset-2 hover:bg-saas-dify-blue-static-hover data-disabled:text-white data-disabled:hover:bg-saas-dify-blue-static'
          : 'border-text-accent bg-transparent text-text-accent hover:bg-state-accent-hover-alt data-disabled:text-text-accent data-disabled:hover:bg-transparent',
        (isPlanDisabled || !canManageBilling) &&
          'data-disabled:bg-components-button-tertiary-bg-disabled data-disabled:text-components-button-tertiary-text-disabled data-disabled:hover:bg-components-button-tertiary-bg-disabled',
      )}
      onClick={needsEducationNotice || needsCycleNotice ? undefined : () => runPlanAction('plan')}
    >
      <span className="min-w-0">{buttonLabel}</span>
    </Button>
  )
  return (
    <Dialog open={confirmationOpen} onOpenChange={setConfirmationOpen}>
      <div
        className="min-w-0 rounded-2xl border border-(--pricing-card-border) bg-background-default px-6 py-8 xl:min-h-[750px] xl:px-[23px] xl:pt-10 xl:pb-11"
        data-plan={plan}
      >
        <div className="flex flex-col gap-[27px]">
          <div className="flex flex-col gap-1">
            <div className="flex flex-wrap items-center gap-3">
              <h3 className="text-3xl leading-10 font-medium tracking-[-0.864px] sm:text-4xl sm:leading-10">
                {planName}
              </h3>
              {badge && (
                <span className="flex h-[26px] items-center rounded-sm bg-state-accent-hover-alt px-2 text-xs leading-[15px] font-semibold text-text-accent uppercase dark:bg-state-accent-hover-alt/85">
                  {badge}
                </span>
              )}
            </div>
            <div className="relative top-px min-h-[34px] text-sm leading-[17px] text-(--pricing-muted)">
              {t(($) => $[`${i18nPrefix}.description`], { ns: 'billing' })}
            </div>
          </div>
          <div className="relative top-[-3px] flex min-h-[30px] flex-wrap items-baseline gap-1.5">
            {isFreePlan && (
              <span className="text-2xl leading-[30px] font-medium">
                {t(($) => $['plansCommon.free'], { ns: 'billing' })}
              </span>
            )}
            {!isFreePlan && (
              <>
                <span
                  className={cn(
                    'text-2xl leading-[30px] font-medium',
                    plan === 'professional' && 'text-text-primary',
                  )}
                >
                  <RollingPrice
                    monthly={planInfo.price}
                    annual={planInfo.price * 10}
                    isYearly={isYearly}
                  />
                </span>
                <span className="text-xl leading-[25px]">
                  {t(($) => $['plansCommon.priceTip'], { ns: 'billing' })}
                  {t(($) => $[`plansCommon.${isYearly ? 'year' : 'month'}`], { ns: 'billing' })}
                </span>
              </>
            )}
          </div>
          <div className="relative min-h-15">
            {showPlanButton && (
              <>
                {needsEducationNotice || needsCycleNotice ? (
                  <DialogTrigger render={planButton} />
                ) : (
                  planButton
                )}
                {needsEducationNotice && (
                  <div className="mt-1.5 text-start system-2xs-medium text-text-tertiary">
                    {t(($) => $.planNotSupportEducationDiscount, { ns: 'education' })}
                  </div>
                )}
                {!canManageBilling && (
                  <div
                    id={permissionNoteId}
                    className="mt-1.5 text-start system-2xs-medium text-text-tertiary"
                  >
                    {t(($) => $.buyPermissionDeniedTip, { ns: 'billing' })}
                  </div>
                )}
              </>
            )}
          </div>
        </div>
        <CloudPlanFeatures plan={plan} />

        <DialogContent className="w-130">
          <DialogHeader>
            <DialogTitle>
              {needsCycleNotice
                ? t(($) => $['pricing.cycleNotice.title'], {
                    ns: 'billing',
                    plan_name: planName,
                    current_billing_cycle: cycleName(billing?.currentBillingInterval === 'year'),
                  })
                : t(($) => $['educationPricingConfirm.title'], { ns: 'education' })}
            </DialogTitle>
            <DialogDescription>
              {needsCycleNotice
                ? t(($) => $['pricing.cycleNotice.description'], {
                    ns: 'billing',
                    target_billing_cycle: cycleName(isYearly),
                  })
                : t(($) => $['educationPricingConfirm.description'], {
                    ns: 'education',
                    selected_plan_name: planName,
                    selected_billing_cycle: cycleName(isYearly),
                  })}
            </DialogDescription>
            <DialogHeaderCloseButton
              aria-label={t(($) => $['operation.close'], { ns: 'common' })}
            />
          </DialogHeader>
          <DialogFooter className="max-sm:flex-col max-sm:items-stretch">
            {needsCycleNotice ? (
              <>
                <DialogClose render={<Button size="lg" />}>
                  {t(($) => $['pricing.cycleNotice.back'], { ns: 'billing' })}
                </DialogClose>
                <Button
                  size="lg"
                  variant="primary"
                  loading={pendingAction === 'plan'}
                  onClick={() => runPlanAction('plan')}
                >
                  {t(($) => $['plansCommon.manageSubscription'], { ns: 'billing' })}
                </Button>
              </>
            ) : (
              <>
                <Button
                  size="lg"
                  onClick={() => runPlanAction('plan')}
                  disabled={pendingAction === 'education'}
                  loading={pendingAction === 'plan'}
                  className="h-auto min-h-9 w-full whitespace-normal sm:w-auto sm:min-w-38"
                >
                  {t(($) => $['educationPricingConfirm.cancel'], { ns: 'education' })}
                </Button>
                <Button
                  variant="primary"
                  size="lg"
                  onClick={() => runPlanAction('education')}
                  disabled={pendingAction === 'plan'}
                  loading={pendingAction === 'education'}
                  className="h-auto min-h-9 w-full whitespace-normal sm:w-auto sm:min-w-61"
                >
                  {t(($) => $['educationPricingConfirm.continue'], { ns: 'education' })}
                </Button>
              </>
            )}
          </DialogFooter>
        </DialogContent>
      </div>
    </Dialog>
  )
}
