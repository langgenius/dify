import type { RbacRole } from '@dify/contracts/api/console/workspaces/types.gen'
import type { AlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import type { RefObject } from 'react'
import { useMutation } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import { DeleteDialog } from './delete-dialog'

export function DeleteRoleDialog({
  handle,
  fallbackFocusRef,
}: {
  handle: AlertDialogHandle<RbacRole>
  fallbackFocusRef: RefObject<HTMLButtonElement | null>
}) {
  const { t } = useTranslation(['permission'])
  const deletion = useMutation(
    consoleQuery.workspaces.current.rbac.roles.byRoleId.delete.mutationOptions({
      meta: { errorToast: false },
    }),
  )

  return (
    <DeleteDialog
      handle={handle}
      deletion={deletion}
      description={t(($) => $['role.deleteDescription'])}
      fallbackFocusRef={fallbackFocusRef}
      onDelete={(role, options) => deletion.mutate({ params: { role_id: role.id } }, options)}
    />
  )
}
