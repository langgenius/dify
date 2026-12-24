import { atom } from 'jotai'
import {
  workspacePermissionKeysAtom,
  workspacePermissionKeysErrorAtom,
  workspacePermissionKeysLoadingAtom,
} from '@/context/permission-state'
import {
  isCurrentWorkspaceDatasetOperatorAtom,
  isCurrentWorkspaceManagerAtom,
} from '@/context/workspace-state'
import { rbacEnabledAtom } from '@/features/system-features/state'
import { hasPermission } from '@/utils/permission'

export const BillingPermission = {
  View: 'billing.view',
  Manage: 'billing.manage',
  SubscriptionManage: 'billing.subscription.manage',
} as const

export const canViewBillingAtom = atom((get) =>
  get(rbacEnabledAtom)
    ? hasPermission(get(workspacePermissionKeysAtom), BillingPermission.View)
    : !get(isCurrentWorkspaceDatasetOperatorAtom),
)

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

export const billingPermissionsLoadingAtom = atom((get) =>
  get(rbacEnabledAtom) ? get(workspacePermissionKeysLoadingAtom) : false,
)

export const billingPermissionsErrorAtom = atom((get) =>
  get(rbacEnabledAtom) ? get(workspacePermissionKeysErrorAtom) : null,
)
