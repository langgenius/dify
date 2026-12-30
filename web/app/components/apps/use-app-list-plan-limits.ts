'use client'

import { useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { getCountQuota, isQuotaReached } from '@/app/components/billing/quota'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'

export function useAppListPlanLimits() {
  const isWorkspaceManager = useAtomValue(isCurrentWorkspaceManagerAtom)
  const { data: isCloud } = useQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition === 'CLOUD',
  })
  const { data: quota } = useQuery(
    consoleQuery.features.get.queryOptions({
      enabled: isCloud === true,
      select: ({ apps }) => getCountQuota(apps),
    }),
  )
  const finiteLimit = typeof quota?.limit === 'number' ? quota.limit : null
  return {
    canUpgrade: isCloud === true && isWorkspaceManager,
    exceededLimit:
      isCloud && quota && finiteLimit !== null && quota.usage > finiteLimit ? finiteLimit : null,
    creationLimit: isCloud && quota && isQuotaReached(quota) ? finiteLimit : null,
  }
}
