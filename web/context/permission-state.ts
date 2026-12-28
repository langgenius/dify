import type { PermissionContext } from '@/utils/permission'
import { atom } from 'jotai'
import { atomWithQuery } from 'jotai-tanstack-query'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import {
  appDeployEnabledAtom,
  resourceAccessConfigAvailableAtom,
} from '@/features/system-features/state'
import { consoleQuery } from '@/service/console'
import { hasPermission } from '@/utils/permission'
import { emptyWorkspacePermissionKeys } from './app-context-normalizers'

const workspacePermissionKeysQueryAtom = atomWithQuery(() => {
  return consoleQuery.workspaces.current.rbac.myPermissions.get.queryOptions()
})

const userProfileQueryAtom = atomWithQuery(() => {
  return userProfileQueryOptions()
})

// Keeps `permissionContextAtom` the same object while the profile only refetches.
const currentUserIdAtom = atom((get) => {
  return get(userProfileQueryAtom).data?.profile.id
})

export const workspacePermissionKeysAtom = atom((get) => {
  return (
    get(workspacePermissionKeysQueryAtom).data?.workspace?.permission_keys ??
    emptyWorkspacePermissionKeys
  )
})

export const permissionContextAtom = atom<PermissionContext>((get) => ({
  currentUserId: get(currentUserIdAtom),
  workspacePermissionKeys: get(workspacePermissionKeysAtom),
  appDeployEnabled: get(appDeployEnabledAtom),
  resourceAccessConfigAvailable: get(resourceAccessConfigAvailableAtom),
}))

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

/** Wait for this before acting on a missing capability, such as redirecting away from a page. */
export const permissionContextLoadingAtom = atom((get) => {
  return get(workspacePermissionKeysLoadingAtom) || get(userProfileQueryAtom).isPending
})

export const workspacePermissionKeysErrorAtom = atom((get) => {
  return get(workspacePermissionKeysQueryAtom).error
})

export const workspacePermissionKeysLoadErrorAtom = atom((get) => {
  const query = get(workspacePermissionKeysQueryAtom)
  return query.data === undefined ? query.error : null
})
