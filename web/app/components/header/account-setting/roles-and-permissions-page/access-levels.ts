import type {
  AccessMatrixItem,
  RbacResourceType,
} from '@dify/contracts/api/console/workspaces/types.gen'

export const RESOURCE_TYPES = [
  'app',
  'dataset',
  'agent',
] as const satisfies readonly RbacResourceType[]

export const ACCESS_LEVELS = ['view', 'edit', 'full'] as const
export type AccessLevel = (typeof ACCESS_LEVELS)[number]

export type AccessLevelDefinition = {
  level: AccessLevel
  /** Every permission of the level, including those of the levels below it. */
  keys: ReadonlySet<string>
  description: string
}

/** What a role can do on a resource type: the highest level it covers and what it has beyond it. */
export type ResourceAccess = {
  level: AccessLevel | null
  extraKeys: string[]
}

const BUILTIN_SETS_BY_LEVEL: Record<RbacResourceType, Record<AccessLevel, readonly string[]>> = {
  app: {
    view: ['app.can_preview', 'app.can_view_and_use'],
    edit: ['app.can_edit'],
    full: ['app.full_access'],
  },
  dataset: {
    view: ['dataset.can_preview'],
    edit: ['dataset.can_edit'],
    full: ['dataset.full_access'],
  },
  agent: {
    view: ['agent.can_preview', 'agent.can_view_access_point'],
    edit: ['agent.can_edit'],
    full: ['agent.full_access'],
  },
}

/** The copy of a level. Knowledge bases call the lowest one a preview: it opens the list only. */
export const getAccessLevelNameKey = (resourceType: RbacResourceType, level: AccessLevel | null) =>
  level === 'view' && resourceType === 'dataset'
    ? 'level.preview'
    : (`level.${level ?? 'none'}` as const)

/** Builds the levels of a resource type from the permission sets the workspace comes with. */
export function getAccessLevels(
  resourceType: RbacResourceType,
  matrix: readonly AccessMatrixItem[],
): AccessLevelDefinition[] {
  const keys = new Set<string>()
  return ACCESS_LEVELS.flatMap((level) => {
    const policies = BUILTIN_SETS_BY_LEVEL[resourceType][level].flatMap((policyKey) => {
      const policy = matrix.find(
        (item) => item.policy?.is_builtin && item.policy.policy_key === policyKey,
      )?.policy
      return policy ? [policy] : []
    })
    if (policies.length === 0) return []
    for (const policy of policies) for (const key of policy.permission_keys ?? []) keys.add(key)
    return [{ level, keys: new Set(keys), description: policies.at(-1)?.description ?? '' }]
  })
}

export function getResourceAccess(
  levels: readonly AccessLevelDefinition[],
  keys: ReadonlySet<string>,
): ResourceAccess {
  const current = levels
    .filter((definition) => [...definition.keys].every((key) => keys.has(key)))
    .at(-1)
  const resourceKeys = levels.at(-1)?.keys ?? []
  return {
    level: current?.level ?? null,
    extraKeys: [...resourceKeys].filter((key) => keys.has(key) && !current?.keys.has(key)),
  }
}

/** Permissions a role holds through the permission sets assigned to it, by the set's name. */
export function getDefaultSetPermissions(
  roleId: string,
  matrix: readonly AccessMatrixItem[],
): Map<string, string> {
  const permissions = new Map<string, string>()
  for (const { policy, roles } of matrix) {
    if (!policy || !roles?.some((role) => role.role_id === roleId)) continue
    for (const key of policy.permission_keys ?? [])
      if (!permissions.has(key)) permissions.set(key, policy.name)
  }
  return permissions
}
