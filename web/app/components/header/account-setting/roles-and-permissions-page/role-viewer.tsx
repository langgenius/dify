import type { RbacRole } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ComponentProps } from 'react'
import { useTranslation } from 'react-i18next'
import { roleDuplicationFilter } from './queries'
import { RoleDetails } from './role-details'
import { ViewerContent } from './viewer-sheet'

export function RoleViewer({
  role,
  shownIdRef,
  onDuplicate,
}: { role: RbacRole } & Pick<ComponentProps<typeof ViewerContent>, 'onDuplicate' | 'shownIdRef'>) {
  const { t } = useTranslation(['permission'])

  return (
    <ViewerContent
      itemId={role.id}
      shownIdRef={shownIdRef}
      title={role.name}
      description={
        role.role_tag === 'owner'
          ? `${t(($) => $['role.ownerOnly'])} ${role.description ?? ''}`
          : role.description
      }
      hint={t(($) => $['role.builtinHint'])}
      duplicationFilter={roleDuplicationFilter(role.id)}
      onDuplicate={onDuplicate}
    >
      <RoleDetails role={role} keys={new Set(role.permission_keys)} />
    </ViewerContent>
  )
}
