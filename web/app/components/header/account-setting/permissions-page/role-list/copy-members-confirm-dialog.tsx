'use client'

import type { AlertDialogProps } from '@langgenius/dify-ui/alert-dialog'
import type { Role } from '@/models/access-control'
import {
  AlertDialog,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@langgenius/dify-ui/alert-dialog'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'

type CopyMembersConfirmDialogProps = Pick<AlertDialogProps, 'open'> &
  Required<Pick<AlertDialogProps, 'onOpenChange'>> & {
    role: Role
    isCopyingRole: boolean
    onDuplicate: (copyMember: boolean) => void
  }

export function CopyMembersConfirmDialog({
  open = true,
  role,
  isCopyingRole,
  onOpenChange,
  onDuplicate,
}: CopyMembersConfirmDialogProps) {
  return (
    <AlertDialog open={open} onOpenChange={onOpenChange}>
      <AlertDialogContent backdropProps={{ forceRender: true }}>
        <CopyMembersConfirmDialogContent
          role={role}
          isCopyingRole={isCopyingRole}
          onDuplicate={onDuplicate}
        />
      </AlertDialogContent>
    </AlertDialog>
  )
}

function CopyMembersConfirmDialogContent({
  role,
  isCopyingRole,
  onDuplicate,
}: Pick<CopyMembersConfirmDialogProps, 'role' | 'isCopyingRole' | 'onDuplicate'>) {
  const { t } = useTranslation(['common', 'permission'])
  const { data: membersOfRole, isPending: isLoadingMembersOfRole } = useQuery(
    consoleQuery.workspaces.current.rbac.roles.byRoleId.members.get.queryOptions({
      input: { params: { role_id: role.id }, query: { page: 1, limit: 9999 } },
    }),
  )
  const memberCount = membersOfRole?.pagination?.total_count ?? 0
  const isLoadingMemberCount = isLoadingMembersOfRole && !membersOfRole
  const isActionDisabled = isCopyingRole || isLoadingMemberCount

  return (
    <>
      <AlertDialogHeader>
        <AlertDialogTitle>
          {t(($) => $['role.copyMembersTitle'], { ns: 'permission' })}
        </AlertDialogTitle>
        <AlertDialogDescription>
          {isLoadingMemberCount
            ? t(($) => $['role.copyMembersLoading'], { ns: 'permission' })
            : t(($) => $['role.copyMembersDescription'], {
                ns: 'permission',
                name: role.name,
                count: memberCount,
              })}
        </AlertDialogDescription>
      </AlertDialogHeader>
      <AlertDialogFooter>
        <AlertDialogConfirmButton
          variant="secondary"
          tone="default"
          disabled={isActionDisabled}
          onClick={() => onDuplicate(false)}
        >
          {t(($) => $['operation.skip'], { ns: 'common' })}
        </AlertDialogConfirmButton>
        <AlertDialogConfirmButton
          tone="default"
          disabled={isLoadingMemberCount}
          loading={isCopyingRole}
          onClick={() => onDuplicate(true)}
        >
          {t(($) => $['operation.copy'], { ns: 'common' })}
        </AlertDialogConfirmButton>
      </AlertDialogFooter>
    </>
  )
}
