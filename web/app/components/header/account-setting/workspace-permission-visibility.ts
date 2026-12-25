import type { GetFeaturesResponse } from '@dify/contracts/api/console/features/types.gen'
import type { GetSystemFeaturesResponse } from '@dify/contracts/api/console/system-features/types.gen'
import type { PermissionCatalogGroup } from '@dify/contracts/api/console/workspaces/types.gen'
import { useQueries, useSuspenseQueries } from '@tanstack/react-query'
import { ENABLE_HITL_IM } from '@/config'
import {
  resourceAccessConfigAvailable,
  systemFeaturesQueryOptions,
} from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'

const RESOURCE_ACCESS_CONFIG_KEYS: ReadonlySet<string> = new Set([
  'app.access_config',
  'app.acl.access_config',
  'dataset.access_config',
  'dataset.acl.access_config',
  'agent.acl.access_config',
])

export type WorkspacePermissionVisibility = {
  deploymentEdition: GetSystemFeaturesResponse['deployment_edition']
  enableAppDeploy: boolean
  enableSkill: boolean
  enableHitlIm: boolean
  imCentrallyManaged: boolean
  resourceAccessConfigAvailable: boolean
}

const selectWorkspaceFeatureVisibility = ({
  enable_skill,
  im_centrally_managed,
}: GetFeaturesResponse) => ({
  enable_skill,
  im_centrally_managed,
})

const featureVisibilityOptions = () =>
  consoleQuery.features.get.queryOptions({
    select: selectWorkspaceFeatureVisibility,
  })

export function buildWorkspacePermissionVisibility(
  systemFeatures: Pick<
    GetSystemFeaturesResponse,
    'deployment_edition' | 'enable_app_deploy' | 'rbac_enabled'
  >,
  features: Pick<GetFeaturesResponse, 'enable_skill' | 'im_centrally_managed'>,
  enableHitlIm = ENABLE_HITL_IM,
): WorkspacePermissionVisibility {
  return {
    deploymentEdition: systemFeatures.deployment_edition,
    enableAppDeploy: systemFeatures.enable_app_deploy,
    enableSkill: features.enable_skill,
    enableHitlIm,
    imCentrallyManaged: features.im_centrally_managed,
    resourceAccessConfigAvailable: resourceAccessConfigAvailable(systemFeatures),
  }
}

// Hides permissions for deployment-unavailable or feature-gated modules in the UI while
// leaving saved grants untouched so toggling temporary rollout flags does not strip them.
export function isWorkspacePermissionVisible(
  key: string,
  visibility: WorkspacePermissionVisibility,
) {
  if (visibility.deploymentEdition === 'ENTERPRISE' && key.startsWith('ip_policy.')) return false
  if (!visibility.enableAppDeploy && key === 'app.acl.deploy') return false
  if (!visibility.enableSkill && key.startsWith('skill.')) return false
  if (!visibility.enableHitlIm && key.startsWith('contact.')) return false
  if ((!visibility.enableHitlIm || visibility.imCentrallyManaged) && key === 'channel.manage')
    return false
  if (!visibility.resourceAccessConfigAvailable && RESOURCE_ACCESS_CONFIG_KEYS.has(key))
    return false
  return true
}

export function filterVisibleCatalogGroups(
  groups: readonly PermissionCatalogGroup[] | undefined,
  visibility: WorkspacePermissionVisibility,
): PermissionCatalogGroup[] | undefined {
  return groups?.map((group) => ({
    ...group,
    permissions: group.permissions?.filter(({ key }) =>
      isWorkspacePermissionVisible(key, visibility),
    ),
  }))
}

export function useWorkspacePermissionVisibility(): WorkspacePermissionVisibility {
  const [{ data: systemFeatures }, { data: features }] = useSuspenseQueries({
    queries: [systemFeaturesQueryOptions(), featureVisibilityOptions()],
  })
  return buildWorkspacePermissionVisibility(systemFeatures, features)
}

export function useOptionalWorkspacePermissionVisibility():
  | WorkspacePermissionVisibility
  | undefined {
  const [{ data: systemFeatures }, { data: features }] = useQueries({
    queries: [systemFeaturesQueryOptions(), featureVisibilityOptions()],
  })
  if (!systemFeatures || !features) return undefined
  return buildWorkspacePermissionVisibility(systemFeatures, features)
}
