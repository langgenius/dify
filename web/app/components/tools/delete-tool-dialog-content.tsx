'use client'

import {
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@langgenius/dify-ui/alert-dialog'
import { useTranslation } from 'react-i18next'

type DeleteToolDialogContentProps = {
  isDeleting: boolean
  onConfirm: () => void
}

export function DeleteToolDialogContent({ isDeleting, onConfirm }: DeleteToolDialogContentProps) {
  const { t } = useTranslation(['common', 'tools'])

  return (
    <AlertDialogContent>
      <AlertDialogHeader>
        <AlertDialogTitle>
          {t(($) => $['createTool.deleteToolConfirmTitle'], { ns: 'tools' })}
        </AlertDialogTitle>
        <AlertDialogDescription>
          {t(($) => $['createTool.deleteToolConfirmContent'], { ns: 'tools' })}
        </AlertDialogDescription>
      </AlertDialogHeader>
      <AlertDialogFooter>
        <AlertDialogCancelButton disabled={isDeleting}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </AlertDialogCancelButton>
        <AlertDialogConfirmButton loading={isDeleting} onClick={onConfirm}>
          {t(($) => $['operation.confirm'], { ns: 'common' })}
        </AlertDialogConfirmButton>
      </AlertDialogFooter>
    </AlertDialogContent>
  )
}
