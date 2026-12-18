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

export type DSLVersionConfirmPayload = {
  versions: {
    importedVersion: string
    systemVersion: string
  }
}

type DSLConfirmModalProps<Payload extends DSLVersionConfirmPayload = DSLVersionConfirmPayload> =
  Pick<AlertDialogProps<Payload>, 'handle' | 'open' | 'onOpenChange' | 'actionsRef'> & {
    versions?: DSLVersionConfirmPayload['versions']
    onConfirm: (payload?: Payload) => void
    confirmLoading?: boolean
    backdropProps?: AlertDialogContentProps['backdropProps']
  }

export function DSLConfirmModalContent({
  versions,
  onConfirm,
  confirmLoading = false,
  backdropProps,
}: {
  versions?: DSLVersionConfirmPayload['versions']
  onConfirm: () => void
  confirmLoading?: boolean
  backdropProps?: AlertDialogContentProps['backdropProps']
}) {
  return (
    <AlertDialogContent backdropProps={backdropProps}>
      <Suspense fallback={<LoadingPlaceholder className="py-10" />}>
        <VersionConfirmBody
          versions={versions}
          onConfirm={onConfirm}
          confirmLoading={confirmLoading}
        />
      </Suspense>
    </AlertDialogContent>
  )
}

function DSLConfirmModal<Payload extends DSLVersionConfirmPayload = DSLVersionConfirmPayload>({
  handle,
  open,
  onOpenChange,
  actionsRef,
  versions,
  onConfirm,
  confirmLoading = false,
  backdropProps,
}: DSLConfirmModalProps<Payload>) {
  return (
    <AlertDialog<Payload>
      handle={handle}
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
      {({ payload }) => (
        <DSLConfirmModalContent
          versions={payload?.versions ?? versions}
          onConfirm={() => onConfirm(payload)}
          confirmLoading={confirmLoading}
          backdropProps={backdropProps}
        />
      )}
    </AlertDialog>
  )
}

function VersionConfirmBody({
  versions,
  onConfirm,
  confirmLoading,
}: {
  versions?: DSLVersionConfirmPayload['versions']
  onConfirm: () => void
  confirmLoading: boolean
}) {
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
