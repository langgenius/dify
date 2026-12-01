'use client'

import { useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { ALL_PLANS } from '@/app/components/billing/config'
import { getCountQuota, isQuotaReached } from '@/app/components/billing/quota'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { subscriptionDowngradePreview } from '@/features/subscription-downgrade/preview-config'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'

export function useAppListPlanLimits() {
  // TODO(subscription-downgrade-preview): Remove the display-only overrides after API integration.
  const preview = subscriptionDowngradePreview.enabled
  const isWorkspaceManager = useAtomValue(isCurrentWorkspaceManagerAtom)
  const mayManageBilling = preview
    ? (subscriptionDowngradePreview.canUpgrade ?? isWorkspaceManager)
    : isWorkspaceManager
  const { data: isCloud } = useQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition === 'CLOUD',
  })
  const { data: quota } = useQuery(
    consoleQuery.features.get.queryOptions({
      enabled: isCloud || preview,
      select: ({ apps }) => getCountQuota(apps),
    }),
  )
  const finiteLimit = typeof quota?.limit === 'number' ? quota.limit : null
  const canUpgrade = isCloud === true && mayManageBilling
  const isOverLimit = isCloud && quota && finiteLimit !== null && quota.usage > finiteLimit

  return {
    canUpgrade,
    preview,
    showNotice: preview || !!isOverLimit,
    limit: finiteLimit ?? ALL_PLANS.sandbox.buildApps,
    showCreationLimit: canUpgrade && (preview || (!!quota && isQuotaReached(quota))),
  }
}
