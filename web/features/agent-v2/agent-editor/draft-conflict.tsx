import { Alert, AlertActions, AlertDescription, AlertTitle } from '@langgenius/dify-ui/alert'
import {
  AlertDialog,
  AlertDialogBody,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useBlocker } from 'react-router'

export function AgentDraftDiscardDialog({
  hasDraftConflict,
  discardAndClose,
  onStay,
}: {
  hasDraftConflict: boolean
  discardAndClose?: () => void
  onStay?: () => void
}) {
  const { t } = useTranslation(['permission'])
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      (hasDraftConflict || !!discardAndClose) && currentLocation.pathname !== nextLocation.pathname,
  )
  const onLeave = blocker.proceed ?? discardAndClose

  return (
    <AlertDialog
      open={!!onLeave}
      onOpenChange={(open) => {
        if (open) return
        blocker.reset?.()
        onStay?.()
      }}
    >
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{t(($) => $['discard.title'])}</AlertDialogTitle>
          <AlertDialogDescription>{t(($) => $['discard.description'])}</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancelButton>{t(($) => $['discard.keepEditing'])}</AlertDialogCancelButton>
          <AlertDialogConfirmButton onClick={onLeave}>
            {t(($) => $['discard.confirm'])}
          </AlertDialogConfirmButton>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

export function AgentDraftConflict({ onReload }: { onReload: () => Promise<boolean> }) {
  const { t } = useTranslation(['workflow', 'permission', 'requestErrors'])
  const [reloadStatus, setReloadStatus] = useState<'idle' | 'pending' | 'failed'>('idle')
  const pending = reloadStatus === 'pending'
  const confirm = async () => {
    setReloadStatus('pending')
    // Success starts a fresh editor session. Keep the local draft visible on failure.
    if (!(await onReload())) setReloadStatus('failed')
  }

  return (
    <AlertDialog
      onOpenChange={(open, details) => {
        if (pending) return details.cancel()
        if (open) setReloadStatus('idle')
      }}
    >
      <Alert type="error">
        <AlertTitle>{t(($) => $['draftConflict.unsaved'])}</AlertTitle>
        <AlertDescription>
          {t(($) => $['code.agent_version_conflict_error'], { ns: 'requestErrors' })}
        </AlertDescription>
        <AlertActions>
          <AlertDialogTrigger render={<Button size="sm" />}>
            {t(($) => $['draftConflict.resolve'])}
          </AlertDialogTrigger>
        </AlertActions>
      </Alert>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{t(($) => $['draftConflict.title'])}</AlertDialogTitle>
          <AlertDialogDescription>
            {t(($) => $['draftConflict.description'])}
          </AlertDialogDescription>
        </AlertDialogHeader>
        {reloadStatus === 'failed' && (
          <AlertDialogBody>
            <Alert type="error">
              <AlertTitle>{t(($) => $['draftConflict.reloadFailed'])}</AlertTitle>
            </Alert>
          </AlertDialogBody>
        )}
        <AlertDialogFooter>
          <AlertDialogCancelButton disabled={pending}>
            {t(($) => $['discard.keepEditing'], { ns: 'permission' })}
          </AlertDialogCancelButton>
          <AlertDialogConfirmButton loading={pending} onClick={() => void confirm()}>
            {t(($) => $['draftConflict.confirmReload'])}
          </AlertDialogConfirmButton>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
