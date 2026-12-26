import type { PermissionCatalogGroup } from '@dify/contracts/api/console/workspaces/types.gen'
import { RESOURCE_TYPES } from './access-levels'

/** Permissions that open only part of what they name until another one is granted. */
const PERMISSION_REQUIREMENTS: Readonly<Record<string, string>> = {
  'agent.acl.edit': 'agent.acl.test_and_run',
  'app.acl.log_and_annotation': 'app.create_and_management',
  'billing.manage': 'billing.view',
  'billing.subscription.manage': 'billing.view',
  'credential.create': 'credential.manage',
  'dataset.acl.pipeline_release': 'dataset.acl.edit',
  'plugin.install': 'plugin.model_config',
  'plugin.model_config': 'plugin.plugin_preferences',
  'skill.delete': 'skill.view',
  'skill.edit': 'skill.view',
  'skill.publish': 'skill.view',
  'workspace.member.manage': 'workspace.role.manage',
}

/** What a role can do with a resource needs the resource to be in the member's list. */
const getPreviewKey = (key: string) =>
  RESOURCE_TYPES.filter((type) => key.startsWith(`${type}.acl.`)).map(
    (type) => `${type}.acl.preview`,
  )[0]

export type MissingRequirement = {
  /** The permission that is held. */
  key: string
  /** The permission it still needs. */
  requiredKey: string
}

/** What can be held besides the draft, and what is expected of it. */
export type RequirementScope = {
  /** The catalog of permissions that can be held. A permission set holds no workspace ones. */
  groups?: readonly PermissionCatalogGroup[]
  /** Permissions held through assigned permission sets. */
  defaultKeys?: readonly string[]
  needsPreview?: boolean
}

/**
 * Finds a permission that the draft still needs, starting from the one selected last. A gap of the
 * baseline is left alone: system roles come with some on purpose, and so do their copies.
 */
export function findMissingRequirement(
  keys: ReadonlySet<string>,
  baselineKeys: readonly string[],
  { groups = [], defaultKeys = [], needsPreview = false }: RequirementScope,
): MissingRequirement | undefined {
  const grantableKeys = new Set(
    groups.flatMap(({ permissions }) => permissions?.map(({ key }) => key) ?? []),
  )
  const held = [...defaultKeys, ...keys]
  const baselineHeld = [...defaultKeys, ...baselineKeys]
  for (const key of [...held].reverse()) {
    if (!grantableKeys.has(key)) continue
    const requiredKey = [
      PERMISSION_REQUIREMENTS[key],
      needsPreview ? getPreviewKey(key) : undefined,
    ].find(
      (required) =>
        required &&
        grantableKeys.has(required) &&
        !held.includes(required) &&
        (!baselineHeld.includes(key) || baselineHeld.includes(required)),
    )
    if (requiredKey) return { key, requiredKey }
  }
  return undefined
}
