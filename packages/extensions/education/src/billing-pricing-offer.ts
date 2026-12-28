import type { BillingPricingOfferExtension } from '@dify/web-sdk/extensions'
import { consoleQuery } from '@dify/web-sdk/console'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

export const educationBillingPricingOffer: BillingPricingOfferExtension = {
  useEligibility: ({ canChangePlan, currentCloudPlan }) => {
    const { data: features } = useQuery(consoleQuery.features.get.queryOptions())
    const checkEligibility =
      canChangePlan &&
      currentCloudPlan === 'sandbox' &&
      features?.education.enabled === true &&
      !features.education.activated
    const educationQuery = useQuery(
      consoleQuery.account.education.get.queryOptions({
        enabled: checkEligibility,
        select: ({ can_redeem_discount }) => can_redeem_discount,
      }),
    )

    return {
      eligible: checkEligibility ? educationQuery.data : false,
      isError: checkEligibility && educationQuery.data === undefined && educationQuery.isError,
      refetch: () => {
        void educationQuery.refetch()
      },
    }
  },
  usePlanCardOffer: ({ billingCycleLabel, billingInterval, eligible, plan, planName }) => {
    const { t } = useTranslation(['education'])
    if (!eligible || plan === 'sandbox') return null

    const isSupported = plan === 'professional' && billingInterval === 'year'
    if (isSupported) {
      return {
        primaryButtonLabel: t(($) => $.useEducationDiscount, { ns: 'education' }),
      }
    }

    return {
      unsupportedNotice: t(($) => $.planNotSupportEducationDiscount, { ns: 'education' }),
      confirmDialog: {
        title: t(($) => $['educationPricingConfirm.title'], { ns: 'education' }),
        description: t(($) => $['educationPricingConfirm.description'], {
          ns: 'education',
          selected_plan_name: planName,
          selected_billing_cycle: billingCycleLabel,
        }),
        proceedWithSelectedLabel: t(($) => $['educationPricingConfirm.cancel'], {
          ns: 'education',
        }),
        switchToOfferLabel: t(($) => $['educationPricingConfirm.continue'], { ns: 'education' }),
        offerPlan: 'professional',
        offerInterval: 'year',
      },
    }
  },
}
