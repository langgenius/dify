import { atom } from 'jotai'
import { atomWithQuery } from 'jotai-tanstack-query'
import { consoleQuery } from '@/service/console'
import { hasPermission } from '@/utils/permission'
import { emptyWorkspacePermissionKeys } from './app-context-normalizers'

const workspacePermissionKeysQueryAtom = atomWithQuery(() => {
  return consoleQuery.workspaces.current.rbac.myPermissions.get.queryOptions()
})

export const workspacePermissionKeysAtom = atom((get) => {
  return (
    get(workspacePermissionKeysQueryAtom).data?.workspace?.permission_keys ??
    emptyWorkspacePermissionKeys
  )
})

export const datasetDefaultPermissionKeysAtom = atom((get) => {
  return get(workspacePermissionKeysQueryAtom).data?.dataset?.default_permission_keys ?? []
})

const agentDefaultPermissionKeysAtom = atom((get) => {
  return get(workspacePermissionKeysQueryAtom).data?.agent?.default_permission_keys ?? []
})

export const canCreateAgentsAtom = atom((get) => {
  return hasPermission(get(workspacePermissionKeysAtom), 'agent.create')
})

export const canImportAgentsAtom = atom((get) => {
  return (
    get(canCreateAgentsAtom) &&
    hasPermission(get(agentDefaultPermissionKeysAtom), 'agent.acl.import_export_dsl')
  )
})

export const workspacePermissionKeysLoadingAtom = atom((get) => {
  return get(workspacePermissionKeysQueryAtom).isPending
})

export const workspacePermissionKeysErrorAtom = atom((get) => {
  return get(workspacePermissionKeysQueryAtom).error
})

export const workspacePermissionKeysLoadErrorAtom = atom((get) => {
  const query = get(workspacePermissionKeysQueryAtom)
  return query.data === undefined ? query.error : null
})
