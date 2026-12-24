import type { RbacResourceType } from '@dify/contracts/api/console/workspaces/types.gen'
import type { AccessControlTemplateLanguage } from '@/i18n/language'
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

export const memberListOptions = (language: AccessControlTemplateLanguage) =>
  consoleQuery.workspaces.current.members.get.queryOptions({ input: { query: { language } } })
