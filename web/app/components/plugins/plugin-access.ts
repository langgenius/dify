import { useQuery, useQueryClient, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import {
  workspacePermissionKeysAtom,
  workspacePermissionKeysLoadErrorAtom,
  workspacePermissionKeysLoadingAtom,
} from '@/context/permission-state'
import {
  currentWorkspaceLoadingAtom,
  isCurrentWorkspaceManagerAtom,
  isCurrentWorkspaceOwnerAtom,
} from '@/context/workspace-state'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import { hasPermission } from '@/utils/permission'
import { PermissionType } from './types'

const policyAdmits = (audience: PermissionType | undefined, isAdminOrOwner: boolean) =>
  audience === PermissionType.everyone || (audience === PermissionType.admin && isAdminOrOwner)

/**
 * What the member may do with the workspace's plugins, updating included in `canInstall`. Roles
 * decide it alone when RBAC is on; otherwise the workspace policy also applies.
 *
 * Every `can*` is false until the answer is known: `isPending` while it loads, `isError` when it
 * could not be loaded.
 */
export function usePluginAccess() {
  const queryClient = useQueryClient()
  const permissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const isLoadingPermissionKeys = useAtomValue(workspacePermissionKeysLoadingAtom)
  const permissionKeysError = useAtomValue(workspacePermissionKeysLoadErrorAtom)
  const isManager = useAtomValue(isCurrentWorkspaceManagerAtom)
  const isOwner = useAtomValue(isCurrentWorkspaceOwnerAtom)
  const isLoadingWorkspace = useAtomValue(currentWorkspaceLoadingAtom)
  const { data: rbacEnabled } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: (features) => features.rbac_enabled,
  })
  const {
    data: policy,
    isPending: isPolicyPending,
    isLoadingError: isPolicyError,
    refetch: refetchPolicy,
  } = useQuery(
    consoleQuery.workspaces.current.plugin.permission.fetch.get.queryOptions({
      enabled: !rbacEnabled,
    }),
  )

  const isAdminOrOwner = isManager || isOwner
  const mayInstall = rbacEnabled || policyAdmits(policy?.install_permission, isAdminOrOwner)
  const canSetPreferences = hasPermission(permissionKeys, 'plugin.plugin_preferences')

  return {
    canInstall: mayInstall && hasPermission(permissionKeys, 'plugin.install'),
    canDelete: mayInstall && hasPermission(permissionKeys, 'plugin.delete'),
    canDebug: rbacEnabled
      ? hasPermission(permissionKeys, 'plugin.debug')
      : policyAdmits(policy?.debug_permission, isAdminOrOwner),
    canSetPreferences,
    canSetPolicy: !rbacEnabled && canSetPreferences,
    isPending: isLoadingWorkspace || isLoadingPermissionKeys || (!rbacEnabled && isPolicyPending),
    isError: permissionKeysError !== null || (!rbacEnabled && isPolicyError),
    retry: () => {
      if (isPolicyError) void refetchPolicy()
      if (permissionKeysError !== null) {
        void queryClient.refetchQueries({
          queryKey: consoleQuery.workspaces.current.rbac.myPermissions.get.queryKey(),
          exact: true,
        })
      }
    },
  }
}
