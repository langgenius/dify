import type {
  RbacResourceType,
  WorkspaceMemberListResponse,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { MutationFilters } from '@tanstack/react-query'
import type { AccessControlTemplateLanguage } from '@/i18n/language'
import type { consoleClient } from '@/service/console'
import { consoleQuery } from '@/service/console'

// A role's access and the permissions to start from are only right with every role and set.
const ALL = { page: 1, limit: 9999 }

const accessPolicyQueries = {
  app: consoleQuery.workspaces.current.rbac.workspace.apps.accessPolicy.get,
  dataset: consoleQuery.workspaces.current.rbac.workspace.datasets.accessPolicy.get,
  agent: consoleQuery.workspaces.current.rbac.workspace.agents.accessPolicy.get,
}

export const roleListOptions = (language: AccessControlTemplateLanguage) =>
  consoleQuery.workspaces.current.rbac.roles.get.queryOptions({
    input: { query: { ...ALL, include_owner: 1, language } },
  })

export const permissionSetListOptions = (
  resourceType: RbacResourceType,
  language: AccessControlTemplateLanguage,
) => accessPolicyQueries[resourceType].queryOptions({ input: { query: { ...ALL, language } } })

/** Every permission a role can hold. */
export const roleCatalogOptions = () =>
  consoleQuery.workspaces.current.rbac.rolePermissions.catalog.get.queryOptions({ input: {} })

/** The permissions a permission set of the resource type can hold. */
export const permissionSetCatalogOptions = (resourceType: RbacResourceType) =>
  consoleQuery.workspaces.current.rbac.rolePermissions.catalog[resourceType].get.queryOptions({
    input: {},
  })

export const memberListOptions = (language: AccessControlTemplateLanguage) =>
  consoleQuery.workspaces.current.members.get.queryOptions({
    input: { query: { language } },
    // Members get their roles on another page, often in another tab.
    staleTime: 0,
  })

export const getRoleMembers = ({ accounts }: WorkspaceMemberListResponse, roleId: string) =>
  accounts.filter((member) => member.roles?.some(({ id }) => id === roleId))

const roleCopy = consoleQuery.workspaces.current.rbac.roles.byRoleId.copy.post
const permissionSetCopy = consoleQuery.workspaces.current.rbac.accessPolicies.byPolicyId.copy.post
type RoleCopyInput = Parameters<
  typeof consoleClient.workspaces.current.rbac.roles.byRoleId.copy.post
>[0]
type PermissionSetCopyInput = Parameters<
  typeof consoleClient.workspaces.current.rbac.accessPolicies.byPolicyId.copy.post
>[0]

/** Finds the running duplication of one role. */
export const roleDuplicationFilter = (roleId: string): MutationFilters => ({
  mutationKey: roleCopy.mutationKey(),
  predicate: ({ state }) => (state.variables as RoleCopyInput).params.role_id === roleId,
})

/** Finds the running duplication of one permission set. */
export const permissionSetDuplicationFilter = (policyId: string): MutationFilters => ({
  mutationKey: permissionSetCopy.mutationKey(),
  predicate: ({ state }) =>
    (state.variables as PermissionSetCopyInput).params.policy_id === policyId,
})
