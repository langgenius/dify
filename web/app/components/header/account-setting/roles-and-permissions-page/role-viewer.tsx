import type { RbacRole } from '@dify/contracts/api/console/workspaces/types.gen'
import { Button } from '@langgenius/dify-ui/button'
import {
  SheetBody,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetHeaderCloseButton,
  SheetTitle,
} from '@langgenius/dify-ui/sheet'
import { useTranslation } from 'react-i18next'
import { RoleDetails } from './role-details'

export function RoleViewer({
  role,
  isDuplicating,
  onDuplicate,
}: {
  role: RbacRole
  isDuplicating: boolean
  onDuplicate: () => void
}) {
  const { t } = useTranslation(['common', 'permission'])

  return (
    <>
      <SheetHeader>
        <SheetTitle>{role.name}</SheetTitle>
        <SheetDescription>
          {role.description}
          {role.role_tag === 'owner' && ` ${t(($) => $['role.ownerOnly'], { ns: 'permission' })}`}
        </SheetDescription>
        <SheetHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </SheetHeader>
      <SheetBody>
        <RoleDetails role={role} keys={new Set(role.permission_keys)} />
      </SheetBody>
      <SheetFooter>
        <p className="me-auto system-xs-regular text-text-tertiary">
          {t(($) => $['role.builtinHint'], { ns: 'permission' })}
        </p>
        <Button loading={isDuplicating} onClick={onDuplicate}>
          {t(($) => $['common.duplicateAction'], { ns: 'permission' })}
        </Button>
      </SheetFooter>
    </>
  )
}
