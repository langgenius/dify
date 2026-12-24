import type { RbacRole } from '@dify/contracts/api/console/workspaces/types.gen'
import type { AlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@langgenius/dify-ui/alert-dialog'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { getAccessControlTemplateLanguage } from '@/i18n/language'
import { consoleQuery } from '@/service/console'
import { getRoleMembers, memberListOptions } from './queries'

/** Asks whether the copy of a role keeps its members. */
export function DuplicateRoleDialog({
  handle,
  onDuplicated,
}: {
  handle: AlertDialogHandle<RbacRole>
  /** Receives the id of the copy. */
  onDuplicated: (id: string) => void
}) {
  const { t } = useTranslation(['common', 'permission'])
  const { data: members } = useQuery(
    memberListOptions(getAccessControlTemplateLanguage(useLocale())),
  )
  const duplication = useMutation(
    consoleQuery.workspaces.current.rbac.roles.byRoleId.copy.post.mutationOptions(),
  )
  const isCopyingMembers = duplication.variables?.body?.copy_member ?? false
  const duplicate = (role: RbacRole, copyMembers: boolean) =>
    duplication.mutate(
      { params: { role_id: role.id }, body: { copy_member: copyMembers } },
      {
        onSuccess: ({ id }) => {
          handle.close()
          onDuplicated(id)
        },
      },
    )

  return (
    <AlertDialog
      handle={handle}
      onOpenChange={(open, details) => {
        if (!open && details.reason !== 'imperative-action' && duplication.isPending)
          details.cancel()
      }}
    >
      {({ payload: role }) =>
        role && (
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>
                {t(($) => $['role.duplicateTitle'], { ns: 'permission', name: role.name })}
              </AlertDialogTitle>
              {members && (
                <AlertDialogDescription>
                  {t(($) => $['role.copyMembersDescription'], {
                    ns: 'permission',
                    name: role.name,
                    count: getRoleMembers(members, role.id).length,
                  })}
                </AlertDialogDescription>
              )}
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancelButton disabled={duplication.isPending}>
                {t(($) => $['operation.cancel'], { ns: 'common' })}
              </AlertDialogCancelButton>
              <AlertDialogConfirmButton
                variant="secondary"
                tone="default"
                disabled={duplication.isPending}
                loading={duplication.isPending && isCopyingMembers}
                onClick={() => duplicate(role, true)}
              >
                {t(($) => $['role.copyWithMembers'], { ns: 'permission' })}
              </AlertDialogConfirmButton>
              <AlertDialogConfirmButton
                tone="default"
                disabled={duplication.isPending}
                loading={duplication.isPending && !isCopyingMembers}
                onClick={() => duplicate(role, false)}
              >
                {t(($) => $['role.copyPermissionsOnly'], { ns: 'permission' })}
              </AlertDialogConfirmButton>
            </AlertDialogFooter>
          </AlertDialogContent>
        )
      }
    </AlertDialog>
  )
}
