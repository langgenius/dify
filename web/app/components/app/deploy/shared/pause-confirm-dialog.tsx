import type { AlertDialogContentProps } from '@langgenius/dify-ui/alert-dialog'
import {
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@langgenius/dify-ui/alert-dialog'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'

export function PauseConfirmDialogContent({
  appName,
  environmentName,
  finalFocus,
  isPending,
  onConfirm,
}: {
  appName: string
  environmentName: string
  finalFocus: AlertDialogContentProps['finalFocus']
  isPending: boolean
  onConfirm: () => void
}) {
  const { t } = useTranslation(['deployments', 'common'])
  const confirmLabelId = useId()

  return (
    <AlertDialogContent finalFocus={finalFocus}>
      <AlertDialogHeader>
        <AlertDialogTitle>{t(($) => $['studio.pauseConfirm.title'])}</AlertDialogTitle>
        <AlertDialogDescription>
          {t(($) => $['studio.pauseConfirm.description'], {
            app: appName,
            environment: environmentName,
          })}
        </AlertDialogDescription>
      </AlertDialogHeader>
      <AlertDialogFooter>
        <AlertDialogCancelButton disabled={isPending}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </AlertDialogCancelButton>
        <AlertDialogConfirmButton
          loading={isPending}
          aria-labelledby={confirmLabelId}
          onClick={onConfirm}
        >
          <span id={confirmLabelId}>{t(($) => $['studio.suspend'])}</span>
        </AlertDialogConfirmButton>
      </AlertDialogFooter>
    </AlertDialogContent>
  )
}
