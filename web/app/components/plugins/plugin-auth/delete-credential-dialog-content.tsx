import {
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@langgenius/dify-ui/alert-dialog'
import { useTranslation } from 'react-i18next'

type DeleteCredentialDialogContentProps = {
  isDeleting: boolean
  disabled: boolean
  onConfirm: () => void
}

export function DeleteCredentialDialogContent({
  isDeleting,
  disabled,
  onConfirm,
}: DeleteCredentialDialogContentProps) {
  const { t } = useTranslation(['common', 'datasetDocuments'])

  return (
    <AlertDialogContent>
      <AlertDialogHeader>
        <AlertDialogTitle>
          {t(($) => $['list.delete.title'], { ns: 'datasetDocuments' })}
        </AlertDialogTitle>
      </AlertDialogHeader>
      <AlertDialogFooter>
        <AlertDialogCancelButton disabled={isDeleting}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </AlertDialogCancelButton>
        <AlertDialogConfirmButton loading={isDeleting} disabled={disabled} onClick={onConfirm}>
          {t(($) => $['operation.confirm'], { ns: 'common' })}
        </AlertDialogConfirmButton>
      </AlertDialogFooter>
    </AlertDialogContent>
  )
}
