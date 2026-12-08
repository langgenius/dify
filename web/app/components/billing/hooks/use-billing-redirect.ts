'use client'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { consoleClient } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { getBillingErrorMessage } from '../billing-error'

export const getEducationCheckout = () =>
  consoleClient.billing.subscription.get({ query: { plan: 'professional', interval: 'year' } })

export function useBillingRedirect<Action extends string>() {
  const { t } = useTranslation(['billing'])
  const describeRequestError = useRequestErrorDescriber()
  const [pendingAction, setPendingAction] = useState<Action | null>(null)

  const redirect = async (action: Action, getUrl: () => Promise<{ url: string }>) => {
    if (pendingAction) return
    setPendingAction(action)
    try {
      const { url } = await getUrl()
      if (!url) throw new Error('Missing billing URL')
      window.location.href = url
    } catch (error) {
      toast.error(getBillingErrorMessage(error, t, describeRequestError))
      setPendingAction(null)
    }
  }

  return { pendingAction, redirect }
}
