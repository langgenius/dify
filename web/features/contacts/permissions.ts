import { atom } from 'jotai'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { rbacEnabledAtom } from '@/features/system-features/state'
import { hasPermission } from '@/utils/permission'

export const canManageContactsAtom = atom((get) =>
  get(rbacEnabledAtom)
    ? hasPermission(get(workspacePermissionKeysAtom), 'contact.manage')
    : get(isCurrentWorkspaceManagerAtom),
)

export const canViewContactsAtom = atom(
  (get) =>
    get(canManageContactsAtom) ||
    (get(rbacEnabledAtom) && hasPermission(get(workspacePermissionKeysAtom), 'contact.view')),
)
