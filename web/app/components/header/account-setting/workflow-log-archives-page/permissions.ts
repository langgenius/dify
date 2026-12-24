import { atom } from 'jotai'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { deploymentEditionAtom, rbacEnabledAtom } from '@/features/system-features/state'
import { hasPermission } from '@/utils/permission'

export const canViewWorkflowLogArchivesAtom = atom((get) => {
  if (get(deploymentEditionAtom) !== 'CLOUD') return false
  return get(rbacEnabledAtom)
    ? hasPermission(get(workspacePermissionKeysAtom), 'workspace.role.manage')
    : get(isCurrentWorkspaceManagerAtom)
})
