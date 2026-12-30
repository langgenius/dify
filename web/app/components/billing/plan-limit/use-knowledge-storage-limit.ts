'use client'

import { useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import { getCountQuota, getVectorSpaceQuota, isQuotaReached } from '../quota'

export function useKnowledgeStorageLimit(enabled: boolean) {
  const manager = useAtomValue(isCurrentWorkspaceManagerAtom)
  const { data: isCloud } = useQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition === 'CLOUD',
  })
  const canUpgrade = isCloud === true && manager
  const canCheckQuota = enabled && isCloud === true
  const { data: quota } = useQuery(
    consoleQuery.features.vectorSpace.get.queryOptions({
      enabled: canCheckQuota,
      meta: { errorToast: false },
      select: (storage) => (storage.usage_unknown ? null : getVectorSpaceQuota(storage)),
    }),
  )
  return {
    canUpgrade,
    canCheckQuota,
    storageLimit:
      canCheckQuota && quota && typeof quota.limit === 'number' && isQuotaReached(quota)
        ? { usage: quota.usage, limit: quota.limit }
        : null,
  }
}

export function useKnowledgeUploadLimit(enabled: boolean) {
  const { canCheckQuota, canUpgrade, storageLimit } = useKnowledgeStorageLimit(enabled)
  const { data: documentsAtLimit } = useQuery(
    consoleQuery.features.get.queryOptions({
      enabled: canCheckQuota,
      select: ({ documents_upload_quota }) => isQuotaReached(getCountQuota(documents_upload_quota)),
    }),
  )
  return {
    canUpgrade,
    storageLimit,
    uploadsRestricted: storageLimit !== null || (canCheckQuota && documentsAtLimit === true),
  }
}
