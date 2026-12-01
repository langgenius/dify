'use client'

import { useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { subscriptionDowngradePreview } from '@/features/subscription-downgrade/preview-config'
import { canManageDowngradeBilling } from '@/features/subscription-downgrade/upgrade-permission'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import { SANDBOX_VECTOR_SPACE_LIMIT_MB } from '../config'
import { getVectorSpaceQuota, isQuotaReached } from '../quota'

export function useKnowledgeStorageLimit(enabled: boolean) {
  const manager = useAtomValue(isCurrentWorkspaceManagerAtom)
  const { data: isCloud } = useQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition === 'CLOUD',
  })
  // TODO(subscription-downgrade-preview): Use the real downgrade and upgrade permission once available.
  const preview = subscriptionDowngradePreview.enabled
  const canUpgrade = isCloud === true && canManageDowngradeBilling(manager)
  const canCheckQuota = enabled && isCloud === true && (manager || preview)
  const { data: quota } = useQuery(
    consoleQuery.features.vectorSpace.get.queryOptions({
      enabled: canCheckQuota,
      meta: { errorToast: false },
      select: (storage) => (storage.usage_unknown ? null : getVectorSpaceQuota(storage)),
    }),
  )
  const finiteLimit = typeof quota?.limit === 'number' ? quota.limit : null
  const quotaReached = quota != null && isQuotaReached(quota)
  return {
    canUpgrade,
    canCheckQuota,
    storageLimit:
      canCheckQuota && (preview || quotaReached)
        ? (finiteLimit ?? SANDBOX_VECTOR_SPACE_LIMIT_MB)
        : null,
  }
}
