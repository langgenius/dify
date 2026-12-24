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

// Temporarily hide resource access configuration UI and Permission Sets on Cloud while
// workspace RBAC rolls out; resource access enforcement remains active on the backend.
export const resourceAccessConfigAvailable = (
  systemFeatures?: ResourceAccessConfigFeatures | null,
) => Boolean(systemFeatures?.rbac_enabled) && systemFeatures?.deployment_edition !== 'CLOUD'

export const datasetPermissionFieldVisible = (
  systemFeatures?: ResourceAccessConfigFeatures | null,
) => !systemFeatures?.rbac_enabled || resourceAccessConfigAvailable(systemFeatures)
