import type { RbacRole } from '@dify/contracts/api/console/workspaces/types.gen'
import type { AlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import {
  AlertDialog,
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
import { memberListOptions } from './queries'

/** Asks whether the copy of a role keeps its members. */
export function DuplicateRoleDialog({ handle }: { handle: AlertDialogHandle<RbacRole> }) {
  const { t } = useTranslation(['common', 'permission'])
  const { data: members } = useQuery(
    memberListOptions(getAccessControlTemplateLanguage(useLocale())),
  )
  const duplication = useMutation(
    consoleQuery.workspaces.current.rbac.roles.byRoleId.copy.post.mutationOptions(),
  )
  const duplicate = (role: RbacRole, copyMembers: boolean) =>
    duplication.mutate(
      { params: { role_id: role.id }, body: { copy_member: copyMembers } },
      { onSuccess: () => handle.close() },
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
                {t(($) => $['role.copyMembersTitle'], { ns: 'permission' })}
              </AlertDialogTitle>
              {members && (
                <AlertDialogDescription>
                  {t(($) => $['role.copyMembersDescription'], {
                    ns: 'permission',
                    name: role.name,
                    count: members.accounts.filter((member) =>
                      member.roles?.some(({ id }) => id === role.id),
                    ).length,
                  })}
                </AlertDialogDescription>
              )}
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogConfirmButton
                variant="secondary"
                tone="default"
                disabled={duplication.isPending}
                onClick={() => duplicate(role, false)}
              >
                {t(($) => $['operation.skip'], { ns: 'common' })}
              </AlertDialogConfirmButton>
              <AlertDialogConfirmButton
                tone="default"
                loading={duplication.isPending}
                onClick={() => duplicate(role, true)}
              >
                {t(($) => $['operation.copy'], { ns: 'common' })}
              </AlertDialogConfirmButton>
            </AlertDialogFooter>
          </AlertDialogContent>
        )
      }
    </AlertDialog>
  )
}
