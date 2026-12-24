import { atom } from 'jotai'
import { atomWithQuery } from 'jotai-tanstack-query'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import {
  isCurrentWorkspaceDatasetOperatorAtom,
  isCurrentWorkspaceManagerAtom,
} from '@/context/workspace-state'
import { deploymentEditionAtom, rbacEnabledAtom } from '@/features/system-features/state'
import { consoleQuery } from '@/service/console'
import { hasPermission } from '@/utils/permission'

const BillingPermission = {
  View: 'billing.view',
  Manage: 'billing.manage',
  SubscriptionManage: 'billing.subscription.manage',
} as const

const billingPermissionsQueryAtom = atomWithQuery((get) => ({
  ...consoleQuery.workspaces.current.rbac.myPermissions.get.queryOptions(),
  enabled: get(rbacEnabledAtom),
}))

export const canViewBillingAtom = atom((get) => {
  if (get(deploymentEditionAtom) !== 'CLOUD') return false
  return get(rbacEnabledAtom)
    ? hasPermission(get(workspacePermissionKeysAtom), BillingPermission.View)
    : !get(isCurrentWorkspaceDatasetOperatorAtom)
})

export const canChangePlanAtom = atom((get) =>
  get(rbacEnabledAtom)
    ? hasPermission(get(workspacePermissionKeysAtom), BillingPermission.Manage)
    : get(isCurrentWorkspaceManagerAtom),
)

export const canManageBillingPortalAtom = atom((get) =>
  get(rbacEnabledAtom)
    ? hasPermission(get(workspacePermissionKeysAtom), BillingPermission.SubscriptionManage)
    : get(isCurrentWorkspaceManagerAtom),
)

export const billingPermissionsLoadingAtom = atom((get) => {
  if (!get(rbacEnabledAtom)) return false
  const query = get(billingPermissionsQueryAtom)
  return query.isPending || (query.data === undefined && query.isFetching)
})

export const billingPermissionsErrorAtom = atom((get) => {
  if (!get(rbacEnabledAtom)) return null
  const query = get(billingPermissionsQueryAtom)
  return query.data === undefined ? query.error : null
})
