import {
  AlertDialog,
  AlertDialogBody,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'

type RemoveAnnotationDialogProps = {
  appId: string
  annotationId: string
  disabled: boolean
  onRemoved: () => void
}

export function RemoveAnnotationDialog({
  appId,
  annotationId,
  disabled,
  onRemoved,
}: RemoveAnnotationDialogProps) {
  const { t } = useTranslation(['appAnnotation', 'appDebug', 'common'])
  const describeRequestError = useRequestErrorDescriber()
  const [open, setOpen] = useState(false)
  const removal = useMutation(
    consoleQuery.apps.byAppId.annotations.byAnnotationId.delete.mutationOptions({
      meta: { errorToast: false },
      onSuccess: () => {
        setOpen(false)
        onRemoved()
      },
    }),
  )
  return (
    <AlertDialog
      open={open}
      onOpenChange={(nextOpen, details) => {
        if (!nextOpen && removal.isPending) details.cancel()
        else setOpen(nextOpen)
      }}
      onOpenChangeComplete={(nextOpen) => {
        if (!nextOpen) removal.reset()
      }}
    >
      <AlertDialogTrigger disabled={disabled} render={<Button variant="ghost" />}>
        <span
          aria-hidden
          className="i-custom-vender-line-communication-message-check-remove size-5"
        />
        {t(($) => $['editModal.removeThisCache'], { ns: 'appAnnotation' })}
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>
            {t(($) => $['feature.annotation.removeConfirm'], { ns: 'appDebug' })}
          </AlertDialogTitle>
        </AlertDialogHeader>
        {removal.isError && (
          <AlertDialogBody>
            <p role="alert" className="text-text-destructive">
              {describeRequestError(
                removal.error,
                t(($) => $['api.actionFailed'], { ns: 'common' }),
              )}
            </p>
          </AlertDialogBody>
        )}
        <AlertDialogFooter>
          <AlertDialogCancelButton disabled={removal.isPending}>
            {t(($) => $['operation.cancel'], { ns: 'common' })}
          </AlertDialogCancelButton>
          <AlertDialogConfirmButton
            loading={removal.isPending}
            onClick={() => {
              if (!removal.isPending)
                removal.mutate({ params: { app_id: appId, annotation_id: annotationId } })
            }}
          >
            {t(($) => $['operation.confirm'], { ns: 'common' })}
          </AlertDialogConfirmButton>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
