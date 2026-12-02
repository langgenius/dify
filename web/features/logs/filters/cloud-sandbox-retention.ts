'use client'

import type { DeploymentEdition } from '@dify/contracts/api/console/system-features/types.gen'
import type { CloudSandboxPlanState } from './log-time-range'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'

export function getCloudSandboxPlanState(
  deploymentEdition: DeploymentEdition,
  plan?: string,
): CloudSandboxPlanState {
  if (deploymentEdition !== 'CLOUD') return 'unrestricted'
  if (!plan) return 'pending'

  return plan === 'sandbox' ? 'sandbox' : 'unrestricted'
}

export function useCloudSandboxPlanStatus(): CloudSandboxPlanState {
  const { data: deploymentEdition } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition,
  })
  const { data: plan } = useQuery(
    consoleQuery.features.get.queryOptions({
      enabled: deploymentEdition === 'CLOUD',
      select: (features) => features.billing.subscription.plan,
    }),
  )

  return getCloudSandboxPlanState(deploymentEdition, plan)
}
