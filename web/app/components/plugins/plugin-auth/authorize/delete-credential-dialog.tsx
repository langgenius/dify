import type { AlertDialogActions } from '@langgenius/dify-ui/alert-dialog'
import type { PluginPayload } from '../types'
import { AlertDialog, AlertDialogTrigger } from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { DeleteCredentialDialogContent } from '../delete-credential-dialog-content'
import { useDeletePluginCredentialHook } from '../hooks/use-credential'

type DeleteCredentialDialogProps = {
  pluginPayload: PluginPayload
  credentialId: string
  disabled: boolean
  onDeleted: () => void
}

export function DeleteCredentialDialog({
  pluginPayload,
  credentialId,
  disabled,
  onDeleted,
}: DeleteCredentialDialogProps) {
  const { t } = useTranslation(['common'])
  const actionsRef = useRef<AlertDialogActions>(null)
  const { mutateAsync: deleteCredential, isPending: isDeleting } =
    useDeletePluginCredentialHook(pluginPayload)
  const handleConfirm = async () => {
    if (isDeleting) return
    try {
      await deleteCredential({ credential_id: credentialId })
    } catch {
      return
    }
    toast.success(t(($) => $['api.actionSuccess'], { ns: 'common' }))
    actionsRef.current?.close()
    onDeleted()
  }

  return (
    <AlertDialog
      actionsRef={actionsRef}
      onOpenChange={(open, details) => {
        if (!open && isDeleting && details.reason !== 'imperative-action') details.cancel()
      }}
    >
      <AlertDialogTrigger disabled={disabled} render={<Button variant="primary" />}>
        {t(($) => $['operation.remove'], { ns: 'common' })}
      </AlertDialogTrigger>
      <DeleteCredentialDialogContent
        isDeleting={isDeleting}
        disabled={disabled}
        onConfirm={() => void handleConfirm()}
      />
    </AlertDialog>
  )
}
