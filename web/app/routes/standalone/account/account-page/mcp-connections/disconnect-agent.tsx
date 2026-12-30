import type { AccountMcpConnectionResponse } from '@dify/contracts/api/console/account/types.gen'
import type { AlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogTitle,
} from '@langgenius/dify-ui/alert-dialog'
import { useMutation } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import { useRequestErrorMessage } from '@/service/use-request-error-message'

/** Confirms ending one signed-in agent; its tokens stop working at once. */
export default function DisconnectAgent({
  handle,
}: {
  handle: AlertDialogHandle<AccountMcpConnectionResponse>
}) {
  const { t } = useTranslation(['accountSettings', 'common'])
  const mutation = useMutation(
    consoleQuery.account.mcpServer.connections.byGrantId.delete.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const errorMessage = useRequestErrorMessage(
    mutation.error,
    t(($) => $['api.actionFailed'], { ns: 'common' }),
  )
  return (
    <AlertDialog
      handle={handle}
      onOpenChange={(open, details) => {
        if (open) mutation.reset()
        else if (mutation.isPending && details.reason !== 'imperative-action') details.cancel()
      }}
    >
      {({ payload: connection }) =>
        connection && (
          <AlertDialogContent className="w-110">
            <div className="flex flex-col gap-6 p-6">
              <AlertDialogTitle>
                {t(($) => $['mcpServer.disconnectTitle'], { name: connection.name })}
              </AlertDialogTitle>
              <AlertDialogDescription>
                {t(($) => $['mcpServer.disconnectDescription'])}
              </AlertDialogDescription>
              {mutation.isError && (
                <p role="alert" className="system-xs-regular text-text-warning">
                  {errorMessage}
                </p>
              )}
              <div className="flex justify-end gap-2">
                <AlertDialogCancelButton disabled={mutation.isPending}>
                  {t(($) => $['operation.cancel'], { ns: 'common' })}
                </AlertDialogCancelButton>
                <AlertDialogConfirmButton
                  loading={mutation.isPending}
                  onClick={() => {
                    if (mutation.isPending) return
                    mutation.mutate(
                      { params: { grant_id: connection.id } },
                      { onSuccess: () => handle.close() },
                    )
                  }}
                >
                  {t(($) => $['mcpServer.disconnect'])}
                </AlertDialogConfirmButton>
              </div>
            </div>
          </AlertDialogContent>
        )
      }
    </AlertDialog>
  )
}
