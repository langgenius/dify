import type { GetSystemFeaturesResponse } from '@dify/contracts/api/console/system-features/types.gen'
import { consoleQuery } from '@/service/console'

export const systemFeaturesQueryOptions = () =>
  consoleQuery.systemFeatures.get.queryOptions({
    staleTime: Infinity,
  })

type ResourceAccessConfigFeatures = Pick<
  GetSystemFeaturesResponse,
  'rbac_enabled' | 'deployment_edition'
>

export const resourceAccessConfigAvailable = (
  systemFeatures?: ResourceAccessConfigFeatures | null,
) => Boolean(systemFeatures?.rbac_enabled)
