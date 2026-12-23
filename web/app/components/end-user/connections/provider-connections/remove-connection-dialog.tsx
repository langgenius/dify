'use client'

import type {
  AlertDialogActions,
  AlertDialogContentProps,
  AlertDialogProps,
} from '@langgenius/dify-ui/alert-dialog'
import type { ConnectionProvider, EndUserConnection } from '../model'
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
} from '@langgenius/dify-ui/alert-dialog'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import ProviderIcon from '../provider-icon'

type Props = Required<Pick<AlertDialogProps, 'open' | 'onOpenChange'>> & {
  provider: ConnectionProvider
  connection: EndUserConnection | null
  finalFocus: AlertDialogContentProps['finalFocus']
  onCloseComplete: () => void
  onRemove: (connection: EndUserConnection) => void | Promise<void>
}

export default function RemoveConnectionDialog({
  provider,
  connection,
  open,
  finalFocus,
  onOpenChange,
  onCloseComplete,
  onRemove,
}: Props) {
  const { t } = useTranslation(['app', 'common'])
  const [pending, setPending] = useState(false)
  const [failed, setFailed] = useState(false)
  const actionsRef = useRef<AlertDialogActions>(null)
  const pendingRef = useRef(false)
  const confirm = async () => {
    if (!connection || pendingRef.current) return
    pendingRef.current = true
    setPending(true)
    setFailed(false)
    try {
      await onRemove(connection)
      actionsRef.current?.close()
    } catch {
      setFailed(true)
    } finally {
      pendingRef.current = false
      setPending(false)
    }
  }

  return (
    <AlertDialog
      open={open}
      actionsRef={actionsRef}
      onOpenChange={(nextOpen, details) => {
        if (!nextOpen && details.reason !== 'imperative-action' && pendingRef.current) {
          details.cancel()
          return
        }
        onOpenChange(nextOpen, details)
      }}
      onOpenChangeComplete={(nextOpen) => {
        if (!nextOpen) {
          setFailed(false)
          onCloseComplete()
        }
      }}
    >
      {connection && (
        <AlertDialogContent finalFocus={finalFocus} className="w-130">
          <AlertDialogHeader>
            <AlertDialogTitle>
              {t(($) => $['endUser.disconnectConnectionTitle'], { ns: 'app' })}
            </AlertDialogTitle>
          </AlertDialogHeader>
          <AlertDialogBody>
            <div className="space-y-5">
              <div className="flex items-center gap-3">
                {connection.connection_type === 'oauth2' ? (
                  <ProviderIcon provider={provider} size="small" />
                ) : (
                  <span
                    aria-hidden="true"
                    className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-background-default-burn text-text-tertiary"
                  >
                    <span className="i-ri-key-2-line size-5" />
                  </span>
                )}
                <span className="min-w-0 system-md-semibold wrap-anywhere text-text-secondary">
                  {connection.account_label ?? connection.name}
                </span>
              </div>
              <AlertDialogDescription>
                {t(($) => $['endUser.disconnectConnectionDescription'], { ns: 'app' })}
              </AlertDialogDescription>
              {failed && (
                <p role="alert" className="system-sm-regular text-text-destructive">
                  {t(($) => $['api.actionFailed'], { ns: 'common' })}
                </p>
              )}
            </div>
          </AlertDialogBody>
          <AlertDialogFooter>
            <AlertDialogCancelButton disabled={pending}>
              {t(($) => $['operation.cancel'], { ns: 'common' })}
            </AlertDialogCancelButton>
            <AlertDialogConfirmButton loading={pending} onClick={confirm}>
              {t(($) => $['endUser.disconnect'], { ns: 'app' })}
            </AlertDialogConfirmButton>
          </AlertDialogFooter>
        </AlertDialogContent>
      )}
    </AlertDialog>
  )
}
