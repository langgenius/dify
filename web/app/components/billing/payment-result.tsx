'use client'

import { useQuery } from '@tanstack/react-query'
import { parseAsStringLiteral, useQueryStates } from 'nuqs'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'

const paymentParams = {
  payment_type: parseAsStringLiteral(['billing']),
  payment_result: parseAsStringLiteral(['succeeded', 'cancelled']),
}

function PlanRefresh() {
  const [startedAt] = useState(Date.now)
  const poll = (plan: string | null | undefined) =>
    (plan && plan !== 'sandbox') || Date.now() - startedAt >= 30_000 ? false : 2000

  useQuery(
    consoleQuery.features.get.queryOptions({
      staleTime: 0,
      retry: false,
      meta: { errorToast: false },
      refetchInterval: (query) => poll(query.state.data?.billing.subscription.plan),
    }),
  )
  useQuery(
    consoleQuery.workspaces.current.summary.get.queryOptions({
      staleTime: 0,
      retry: false,
      meta: { errorToast: false },
      refetchInterval: (query) => poll(query.state.data?.plan),
    }),
  )
  return null
}

export function PaymentResult() {
  const { t } = useTranslation(['common'])
  const [payment, setPayment] = useQueryStates(paymentParams)
  const { payment_type: type, payment_result: result } = payment
  const [refreshPlan] = useState(type === 'billing' && result === 'succeeded')
  const shownRef = useRef(false)

  useEffect(() => {
    if (type !== 'billing' || !result || shownRef.current) return
    shownRef.current = true
    if (result === 'succeeded')
      toast.success(t(($) => $['actionMsg.paySucceeded'], { ns: 'common' }))
    else toast.warning(t(($) => $['actionMsg.payCancelled'], { ns: 'common' }))
    void setPayment(null)
  }, [type, result, setPayment, t])

  return refreshPlan ? <PlanRefresh /> : null
}
