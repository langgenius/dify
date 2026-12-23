import type { AlertDialogActions } from '@langgenius/dify-ui/alert-dialog'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { modelCredentialDialog } from './handle'

type DeleteCredentialProps = {
  disabled: boolean
  isDeleting: boolean
  onDelete: (options: { onSuccess: () => void }) => void
}

export function DeleteCredential({ disabled, isDeleting, onDelete }: DeleteCredentialProps) {
  const { t } = useTranslation(['common', 'modelProvider'])
  const actionsRef = useRef<AlertDialogActions>(null)

  return (
    <AlertDialog
      actionsRef={actionsRef}
      onOpenChange={(open, details) => {
        if (!open && isDeleting && details.reason !== 'imperative-action') details.cancel()
      }}
    >
      <AlertDialogTrigger
        render={<Button variant="primary" tone="destructive" disabled={disabled} />}
      >
        {t(($) => $['operation.remove'], { ns: 'common' })}
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>
            {t(($) => $['modelProvider.confirmDelete'], { ns: 'modelProvider' })}
          </AlertDialogTitle>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancelButton disabled={isDeleting}>
            {t(($) => $['operation.cancel'], { ns: 'common' })}
          </AlertDialogCancelButton>
          <AlertDialogConfirmButton
            loading={isDeleting}
            onClick={() =>
              onDelete({
                onSuccess: () => {
                  actionsRef.current?.close()
                  modelCredentialDialog.close()
                },
              })
            }
          >
            {t(($) => $['operation.confirm'], { ns: 'common' })}
          </AlertDialogConfirmButton>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
