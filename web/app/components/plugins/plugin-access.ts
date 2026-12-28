import { useQuery, useQueryClient, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import {
  workspacePermissionKeysAtom,
  workspacePermissionKeysLoadErrorAtom,
  workspacePermissionKeysLoadingAtom,
} from '@/context/permission-state'
import {
  currentWorkspaceLoadErrorAtom,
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
 * What the member may do with the workspace's plugins. Permission keys decide it alone when RBAC is
 * on; otherwise the workspace policy also applies, and the member's role where that policy says
 * admins.
 *
 * A `can*` is false while one of its own inputs is missing. For installing, `isInstallPending` and
 * `isInstallError` tell that apart from a refusal, and `retryInstall` loads what failed again.
 */
export function usePluginAccess() {
  const queryClient = useQueryClient()
  const permissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const isLoadingPermissionKeys = useAtomValue(workspacePermissionKeysLoadingAtom)
  const permissionKeysError = useAtomValue(workspacePermissionKeysLoadErrorAtom)
  const isManager = useAtomValue(isCurrentWorkspaceManagerAtom)
  const isOwner = useAtomValue(isCurrentWorkspaceOwnerAtom)
  const isLoadingWorkspace = useAtomValue(currentWorkspaceLoadingAtom)
  const workspaceError = useAtomValue(currentWorkspaceLoadErrorAtom)
  const { data: rbacEnabled } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: (features) => features.rbac_enabled,
  })
  const {
    data: policy,
    isPending: isPolicyPending,
    isLoadingError: isPolicyLoadError,
    refetch: refetchPolicy,
  } = useQuery(
    consoleQuery.workspaces.current.plugin.permission.fetch.get.queryOptions({
      enabled: !rbacEnabled,
    }),
  )

  const isAdminOrOwner = isManager || isOwner
  const installNeedsRole = !rbacEnabled && policy?.install_permission === PermissionType.admin
  const isPolicyError = !rbacEnabled && isPolicyLoadError
  const isPermissionKeysError = permissionKeysError !== null
  const isRoleError = installNeedsRole && workspaceError !== null

  const mayInstall = rbacEnabled || policyAdmits(policy?.install_permission, isAdminOrOwner)
  const canInstall = mayInstall && hasPermission(permissionKeys, 'plugin.install')
  const canUpdate = rbacEnabled ? hasPermission(permissionKeys, 'plugin.model_config') : canInstall
  const canSetPreferences = hasPermission(permissionKeys, 'plugin.plugin_preferences')

  return {
    canInstall,
    canUpdate,
    /** The new version is uploaded like an installation before the update. */
    canUpdateFromGitHub: canUpdate && canInstall,
    canDelete: mayInstall && hasPermission(permissionKeys, 'plugin.delete'),
    /** A package cannot update an installed plugin, so that plugin is uninstalled first. */
    canReplaceWithPackage:
      canInstall && (!rbacEnabled || hasPermission(permissionKeys, 'plugin.delete')),
    canDebug: rbacEnabled
      ? hasPermission(permissionKeys, 'plugin.debug')
      : policyAdmits(policy?.debug_permission, isAdminOrOwner),
    canSetPreferences,
    canSetPolicy: !rbacEnabled && canSetPreferences,
    isInstallPending:
      isLoadingPermissionKeys ||
      (!rbacEnabled && isPolicyPending) ||
      (installNeedsRole && isLoadingWorkspace),
    isInstallError: isPermissionKeysError || isPolicyError || isRoleError,
    retryInstall: () => {
      const { rbac, summary } = consoleQuery.workspaces.current
      if (isPolicyError) void refetchPolicy()
      if (isPermissionKeysError)
        void queryClient.refetchQueries({
          queryKey: rbac.myPermissions.get.queryKey(),
          exact: true,
        })
      if (isRoleError)
        void queryClient.refetchQueries({ queryKey: summary.get.queryKey(), exact: true })
    },
  }
}
