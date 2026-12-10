import type { AlertDialogContentProps, AlertDialogProps } from '@langgenius/dify-ui/alert-dialog'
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
import { Suspense } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'

type DSLConfirmModalProps = Pick<AlertDialogProps, 'open' | 'onOpenChange' | 'actionsRef'> & {
  versions?: {
    importedVersion: string
    systemVersion: string
  }
  onConfirm: () => void
  confirmLoading?: boolean
  backdropProps?: AlertDialogContentProps['backdropProps']
}

function DSLConfirmModal({
  open,
  onOpenChange,
  actionsRef,
  versions,
  onConfirm,
  confirmLoading = false,
  backdropProps,
}: DSLConfirmModalProps) {
  return (
    <AlertDialog
      open={open}
      actionsRef={actionsRef}
      onOpenChange={(nextOpen, details) => {
        if (!nextOpen && details.reason !== 'imperative-action' && confirmLoading) {
          details.cancel()
          return
        }
        onOpenChange?.(nextOpen, details)
      }}
    >
      <AlertDialogContent backdropProps={backdropProps}>
        <Suspense fallback={<LoadingPlaceholder className="py-10" />}>
          <VersionConfirmBody
            versions={versions}
            onConfirm={onConfirm}
            confirmLoading={confirmLoading}
          />
        </Suspense>
      </AlertDialogContent>
    </AlertDialog>
  )
}

function VersionConfirmBody({
  versions,
  onConfirm,
  confirmLoading,
}: Pick<DSLConfirmModalProps, 'versions' | 'onConfirm'> & { confirmLoading: boolean }) {
  const { t } = useTranslation(['app'])

  return (
    <>
      <AlertDialogHeader>
        <AlertDialogTitle>
          {t(($) => $['newApp.appCreateDSLErrorTitle'], { ns: 'app' })}
        </AlertDialogTitle>
        <AlertDialogDescription render={<div />}>
          <div>{t(($) => $['newApp.appCreateDSLErrorPart1'], { ns: 'app' })}</div>
          <div>{t(($) => $['newApp.appCreateDSLErrorPart2'], { ns: 'app' })}</div>
          <br />
          <div>
            {t(($) => $['newApp.appCreateDSLErrorPart3'], { ns: 'app' })}
            <span className="system-md-medium">{versions?.importedVersion}</span>
          </div>
          <div>
            {t(($) => $['newApp.appCreateDSLErrorPart4'], { ns: 'app' })}
            <span className="system-md-medium">{versions?.systemVersion}</span>
          </div>
        </AlertDialogDescription>
      </AlertDialogHeader>
      <AlertDialogFooter>
        <AlertDialogCancelButton disabled={confirmLoading}>
          {t(($) => $['newApp.Cancel'], { ns: 'app' })}
        </AlertDialogCancelButton>
        <AlertDialogConfirmButton tone="default" onClick={onConfirm} loading={confirmLoading}>
          {t(($) => $['newApp.Confirm'], { ns: 'app' })}
        </AlertDialogConfirmButton>
      </AlertDialogFooter>
    </>
  )
}

export default DSLConfirmModal
