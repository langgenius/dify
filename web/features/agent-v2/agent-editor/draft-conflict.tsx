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

export function AgentDraftConflict({ onReload }: { onReload: () => Promise<boolean> }) {
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) => currentLocation.pathname !== nextLocation.pathname,
  )
  return <DraftConflictAlert onReload={onReload} onLeave={blocker.proceed} onStay={blocker.reset} />
}

export function DraftConflictAlert({
  onReload,
  onLeave,
  onStay,
}: {
  onReload?: () => Promise<boolean>
  onLeave?: () => void
  onStay?: () => void
}) {
  const { t } = useTranslation(['workflow', 'permission', 'requestErrors'])
  const [reloadOpen, setReloadOpen] = useState(false)
  const [reloadStatus, setReloadStatus] = useState<'idle' | 'pending' | 'failed'>('idle')
  const leaving = !!onLeave
  const pending = reloadStatus === 'pending'
  const confirm = async () => {
    if (onLeave) {
      onLeave()
      return
    }
    if (!onReload) return
    setReloadStatus('pending')
    // Success starts a fresh editor session. Keep the local draft visible on failure.
    if (!(await onReload())) setReloadStatus('failed')
  }

  return (
    <AlertDialog
      open={leaving || reloadOpen}
      onOpenChange={(open, details) => {
        if (pending) return details.cancel()
        if (!open && leaving) onStay?.()
        setReloadOpen(open)
        setReloadStatus('idle')
      }}
    >
      {onReload && (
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
      )}
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>
            {leaving
              ? t(($) => $['discard.title'], { ns: 'permission' })
              : t(($) => $['draftConflict.title'])}
          </AlertDialogTitle>
          <AlertDialogDescription>
            {leaving
              ? t(($) => $['discard.description'], { ns: 'permission' })
              : t(($) => $['draftConflict.description'])}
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
            {leaving
              ? t(($) => $['discard.confirm'], { ns: 'permission' })
              : t(($) => $['draftConflict.confirmReload'])}
          </AlertDialogConfirmButton>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
