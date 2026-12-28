import { atom } from 'jotai'
import {
  workspacePermissionKeysAtom,
  workspacePermissionKeysLoadErrorAtom,
  workspacePermissionKeysLoadingAtom,
} from '@/context/permission-state'
import {
  isCurrentWorkspaceDatasetOperatorAtom,
  isCurrentWorkspaceManagerAtom,
} from '@/context/workspace-state'
import { deploymentEditionAtom, rbacEnabledAtom } from '@/features/system-features/state'
import { hasPermission } from '@/utils/permission'

const BillingPermission = {
  View: 'billing.view',
  Manage: 'billing.manage',
  SubscriptionManage: 'billing.subscription.manage',
} as const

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
  return get(workspacePermissionKeysLoadingAtom)
})

export const billingPermissionsErrorAtom = atom((get) => {
  if (!get(rbacEnabledAtom)) return null
  return get(workspacePermissionKeysLoadErrorAtom)
})
