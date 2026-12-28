import type { EducationStatusResponse } from '@dify/contracts/api/console/account/types.gen'
import { canChangePlanAtom } from '@dify/web-sdk/billing'
import { consoleQuery } from '@dify/web-sdk/console'
import { systemFeaturesQueryOptions } from '@dify/web-sdk/state'
import { Button, buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { useMutation, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'

const selectEducationPlanStatus = ({
  allow_refresh,
  can_redeem_discount,
  is_student,
}: EducationStatusResponse) => ({
  isAboutToExpire: allow_refresh,
  canRedeemEducationDiscount: can_redeem_discount,
  isEducationAccount: is_student,
})

export function BillingPlanEducationActions() {
  const { t } = useTranslation(['education'])
  const { data: deploymentEdition } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition,
  })
  const isCloudEdition = deploymentEdition === 'CLOUD'
  const canChangePlan = useAtomValue(canChangePlanAtom)
  const { data: features } = useSuspenseQuery(consoleQuery.features.get.queryOptions())
  const enableEducationPlan = features.education.enabled
  const { data: educationStatus } = useQuery(
    consoleQuery.account.education.get.queryOptions({
      enabled: isCloudEdition && enableEducationPlan,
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

  if (!isCloudEdition || !enableEducationPlan) return null

  return (
    <>
      {(!isEducationAccount || isAboutToExpire) && (
        <Link
          className={cn(
            buttonVariants({ variant: 'ghost' }),
            'h-auto min-h-8 max-w-full wrap-anywhere whitespace-normal',
          )}
          to="/education/verify"
        >
          <span className="i-ri-graduation-cap-line size-4 shrink-0" aria-hidden="true" />
          {t(($) => $.toVerified, { ns: 'education' })}
        </Link>
      )}
      {isEducationAccount && canRedeemEducationDiscount && type === 'sandbox' && canChangePlan && (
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
    </>
  )
}
