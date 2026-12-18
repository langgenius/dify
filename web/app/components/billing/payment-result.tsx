'use client'

import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { noop, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { usePathname, useRouter, useSearchParams } from '@/next/navigation'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'

const retryDelays = [2000, 4000, 8000, 16000]

function useRefreshPlanAfterCheckout(enabled: boolean) {
  const client = useQueryClient()
  const timer = useTimeout()

  useEffect(() => {
    if (!enabled) return
    let stopped = false
    // The checkout redirect can arrive before the invoice webhook grants the paid plan.
    const refresh = async (attempt: number) => {
      const options = { staleTime: 0, retry: false, meta: { errorToast: false } } as const
      const [workspace, features] = await Promise.all([
        client.query(consoleQuery.workspaces.current.summary.get.queryOptions(options)).catch(noop),
        client.query(consoleQuery.features.get.queryOptions(options)).catch(noop),
      ])
      if (stopped) return
      const plan = workspace?.plan
      const settled = plan && plan !== 'sandbox' && plan === features?.billing.subscription.plan
      const delay = retryDelays[attempt]
      if (!settled && delay !== undefined) {
        timer.start(delay, () => void refresh(attempt + 1))
        return
      }
      // A late webhook should still be picked up on the next focus or mount.
      if (!settled) {
        void invalidateQueryKeys(
          client,
          [
            consoleQuery.workspaces.current.summary.get.queryKey(),
            consoleQuery.features.get.queryKey(),
          ],
          { refetchType: 'none' },
        )
      }
      void invalidateQueryKeys(client, [consoleQuery.workspaces.get.queryKey()])
    }
    void refresh(0)
    return () => {
      stopped = true
      timer.clear()
    }
  }, [client, enabled, timer])
}

export function PaymentResult() {
  const router = useRouter()
  const pathname = usePathname()
  const searchParams = useSearchParams()
  const { t } = useTranslation(['common'])
  const callbackPage = pathname === '/' || pathname === '/apps'
  const billing = callbackPage && searchParams.get('payment_type') === 'billing'
  const payment = billing || (callbackPage && searchParams.get('provider_name') === 'anthropic')
  const result = searchParams.get('payment_result')
  // Checkout returns in a new document. Keep refreshing after the URL has been cleaned.
  const [refreshPlan] = useState(billing && result === 'succeeded')
  useRefreshPlanAfterCheckout(refreshPlan)

  const shownRef = useRef(false)
  useEffect(() => {
    if (!payment || shownRef.current) return
    if (result === 'succeeded')
      toast.success(t(($) => $['actionMsg.paySucceeded'], { ns: 'common' }))
    else if (result === 'cancelled')
      toast.warning(t(($) => $['actionMsg.payCancelled'], { ns: 'common' }))
    else return
    shownRef.current = true
    const remaining = new URLSearchParams(searchParams)
    remaining.delete('payment_result')
    if (billing) remaining.delete('payment_type')
    if (remaining.get('provider_name') === 'anthropic') remaining.delete('provider_name')
    router.replace(remaining.size ? `/?${remaining}` : '/')
  }, [billing, payment, result, router, searchParams, t])

  return null
}
