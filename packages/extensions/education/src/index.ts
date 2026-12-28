import type { DifyWebExtension } from '@dify/web-sdk/extensions'
import { BillingPlanEducationActions } from './billing-plan-actions'
import { educationBillingPricingOffer } from './billing-pricing-offer'
import { EducationExpireNotice } from './expire-notice'

export const extension: DifyWebExtension = {
  id: 'education',
  slots: {
    'apps.list.overlay': EducationExpireNotice,
    'billing.plan.actions': BillingPlanEducationActions,
  },
  billingPricingOffer: educationBillingPricingOffer,
}
