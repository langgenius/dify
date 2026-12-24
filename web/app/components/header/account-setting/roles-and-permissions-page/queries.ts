import type {
  RbacResourceType,
  WorkspaceMemberListResponse,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { AccessControlTemplateLanguage } from '@/i18n/language'
import { consoleQuery } from '@/service/console'

// A role's access and the permissions to start from are only right with every role and set.
const ALL = { page: 1, limit: 9999 }

// The lists and editors show these failures in place, with a retry.
const meta = { errorToast: false } as const

const accessPolicyQueries = {
  app: consoleQuery.workspaces.current.rbac.workspace.apps.accessPolicy.get,
  dataset: consoleQuery.workspaces.current.rbac.workspace.datasets.accessPolicy.get,
  agent: consoleQuery.workspaces.current.rbac.workspace.agents.accessPolicy.get,
}

export const roleListOptions = (language: AccessControlTemplateLanguage) =>
  consoleQuery.workspaces.current.rbac.roles.get.queryOptions({
    input: { query: { ...ALL, include_owner: 1, language } },
    meta,
  })

export const permissionSetListOptions = (
  resourceType: RbacResourceType,
  language: AccessControlTemplateLanguage,
) =>
  accessPolicyQueries[resourceType].queryOptions({ input: { query: { ...ALL, language } }, meta })

/** Every permission a role can hold. */
export const roleCatalogOptions = () =>
  consoleQuery.workspaces.current.rbac.rolePermissions.catalog.get.queryOptions({ input: {}, meta })

/** The permissions a permission set of the resource type can hold. */
export const permissionSetCatalogOptions = (resourceType: RbacResourceType) =>
  consoleQuery.workspaces.current.rbac.rolePermissions.catalog[resourceType].get.queryOptions({
    input: {},
    meta,
  })

export const memberListOptions = (language: AccessControlTemplateLanguage) =>
  consoleQuery.workspaces.current.members.get.queryOptions({ input: { query: { language } } })

export const getRoleMembers = ({ accounts }: WorkspaceMemberListResponse, roleId: string) =>
  accounts.filter((member) => member.roles?.some(({ id }) => id === roleId))
