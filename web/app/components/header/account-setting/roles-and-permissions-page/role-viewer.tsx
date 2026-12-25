import type { RbacRole } from '@dify/contracts/api/console/workspaces/types.gen'
import { useTranslation } from 'react-i18next'
import { roleDuplicationFilter } from './queries'
import { RoleDetails } from './role-details'
import { ViewerContent } from './viewer-sheet'

export function RoleViewer({
  role,
  requiresUpgrade = false,
  duplicateDisabled = false,
  onDuplicate,
}: {
  role: RbacRole
  requiresUpgrade?: boolean
  duplicateDisabled?: boolean
  onDuplicate: () => void
}) {
  const { t } = useTranslation(['permission'])

  return (
    <ViewerContent
      title={role.name}
      description={
        role.role_tag === 'owner'
          ? `${t(($) => $['role.ownerOnly'])} ${role.description ?? ''}`
          : role.description
      }
      hint={
        requiresUpgrade
          ? t(($) => $['role.upgradeTip.description'])
          : role.is_builtin
            ? t(($) => $['role.builtinHint'])
            : undefined
      }
      duplicationFilter={roleDuplicationFilter(role.id)}
      duplicateDisabled={duplicateDisabled}
      onDuplicate={onDuplicate}
    >
      <RoleDetails role={role} keys={new Set(role.permission_keys)} />
    </ViewerContent>
  )
}
