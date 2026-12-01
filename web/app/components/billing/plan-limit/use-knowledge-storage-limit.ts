'use client'

import { useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import { getVectorSpaceQuota, isQuotaReached } from '../quota'

export function useKnowledgeStorageLimit(enabled: boolean) {
  const manager = useAtomValue(isCurrentWorkspaceManagerAtom)
  const { data: isCloud } = useQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition === 'CLOUD',
  })
  const canUpgrade = manager && isCloud === true
  const { data: quota } = useQuery(
    consoleQuery.features.vectorSpace.get.queryOptions({
      enabled: enabled && canUpgrade,
      meta: { errorToast: false },
      select: (storage) => (storage.usage_unknown ? null : getVectorSpaceQuota(storage)),
    }),
  )
  return {
    canUpgrade,
    storageLimit:
      enabled && canUpgrade && quota && quota.limit !== 'unlimited' && isQuotaReached(quota)
        ? quota.limit
        : null,
  }
}
