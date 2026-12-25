import type { GetFeaturesResponse } from '@dify/contracts/api/console/features/types.gen'
import type { GetSystemFeaturesResponse } from '@dify/contracts/api/console/system-features/types.gen'
import type { PermissionCatalogGroup } from '@dify/contracts/api/console/workspaces/types.gen'
import { useQueries, useSuspenseQueries } from '@tanstack/react-query'
import {
  isContactsImPlatformEnabled,
  isContactsManagementEnabled,
} from '@/features/contacts/feature-flag'
import {
  resourceAccessConfigAvailable,
  systemFeaturesQueryOptions,
} from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'

const RESOURCE_ACCESS_CONFIG_KEYS: ReadonlySet<string> = new Set([
  'app.access_config',
  'app.acl.access_config',
  'dataset.access_config',
  'agent.acl.access_config',
])

type PermissionVisibilitySystemFeatures = Pick<
  GetSystemFeaturesResponse,
  'deployment_edition' | 'enable_app_deploy' | 'rbac_enabled'
>

type PermissionVisibilityFeatures = Pick<
  GetFeaturesResponse,
  'enable_knowledge_fs' | 'enable_skill' | 'im_centrally_managed'
>

const selectWorkspaceFeatureVisibility = ({
  enable_knowledge_fs,
  enable_skill,
  im_centrally_managed,
}: GetFeaturesResponse): PermissionVisibilityFeatures => ({
  enable_knowledge_fs,
  enable_skill,
  im_centrally_managed,
})

const featureVisibilityOptions = () =>
  consoleQuery.features.get.queryOptions({
    select: selectWorkspaceFeatureVisibility,
  })

// Hides permissions for deployment-unavailable or feature-gated modules in the UI while
// leaving saved grants untouched so toggling temporary rollout flags does not strip them.
export function isWorkspacePermissionVisible(
  key: string,
  systemFeatures: PermissionVisibilitySystemFeatures,
  features: PermissionVisibilityFeatures,
) {
  if (systemFeatures.deployment_edition === 'ENTERPRISE' && key.startsWith('ip_policy.'))
    return false
  if (!systemFeatures.enable_app_deploy && key === 'app.acl.deploy') return false
  if (!features.enable_skill && key.startsWith('skill.')) return false
  if (!isContactsManagementEnabled() && key.startsWith('contact.')) return false
  if (!isContactsImPlatformEnabled(features.im_centrally_managed) && key === 'channel.manage')
    return false
  if (key === 'dataset.acl.access_config') {
    return resourceAccessConfigAvailable(systemFeatures) || features.enable_knowledge_fs
  }
  if (!resourceAccessConfigAvailable(systemFeatures) && RESOURCE_ACCESS_CONFIG_KEYS.has(key))
    return false
  return true
}

export function filterVisibleCatalogGroups(
  groups: readonly PermissionCatalogGroup[] | undefined,
  isVisible: (key: string) => boolean,
): PermissionCatalogGroup[] | undefined {
  return groups?.map((group) => ({
    ...group,
    permissions: group.permissions?.filter(({ key }) => isVisible(key)),
  }))
}

export function useWorkspacePermissionVisibility(): (key: string) => boolean {
  const [{ data: systemFeatures }, { data: features }] = useSuspenseQueries({
    queries: [systemFeaturesQueryOptions(), featureVisibilityOptions()],
  })
  return (key: string) => isWorkspacePermissionVisible(key, systemFeatures, features)
}

export function useOptionalWorkspacePermissionVisibility(): ((key: string) => boolean) | undefined {
  const [{ data: systemFeatures }, { data: features }] = useQueries({
    queries: [systemFeaturesQueryOptions(), featureVisibilityOptions()],
  })
  if (!systemFeatures || !features) return undefined
  return (key: string) => isWorkspacePermissionVisible(key, systemFeatures, features)
}
