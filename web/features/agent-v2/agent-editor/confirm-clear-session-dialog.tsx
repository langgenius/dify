'use client'

import type { AlertDialogActions, AlertDialogProps } from '@langgenius/dify-ui/alert-dialog'
import type { ReactElement, ReactNode } from 'react'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@langgenius/dify-ui/alert-dialog'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'

export function AgentConfigureClearSessionConfirmDialog({
  children,
  confirmDisabled = false,
  open,
  title,
  onOpenChange,
  onConfirm,
}: Pick<AlertDialogProps, 'open' | 'onOpenChange'> & {
  children?: ReactElement
  confirmDisabled?: boolean
  title?: ReactNode
  onConfirm: () => boolean | void | Promise<boolean | void>
}) {
  const { t } = useTranslation(['agentV2'])
  const { t: tCommon } = useTranslation(['common'])
  const actionsRef = useRef<AlertDialogActions>(null)
  const [isConfirming, setIsConfirming] = useState(false)
  const handleOpenChange: NonNullable<AlertDialogProps['onOpenChange']> = (nextOpen, details) => {
    if (!nextOpen && details.reason !== 'imperative-action' && isConfirming) {
      details.cancel()
      return
    }
    onOpenChange?.(nextOpen, details)
  }

  const handleConfirm = async () => {
    setIsConfirming(true)
    try {
      const shouldClose = await onConfirm()
      if (shouldClose !== false) actionsRef.current?.close()
    } catch {
      // Keep the dialog open so the user can retry the failed action.
    } finally {
      setIsConfirming(false)
    }
  }

  return (
    <AlertDialog open={open} actionsRef={actionsRef} onOpenChange={handleOpenChange}>
      {children && <AlertDialogTrigger render={children} />}
      <AlertDialogContent backdropProps={{ forceRender: true }}>
        <AlertDialogHeader>
          <AlertDialogTitle>
            {title ?? t(($) => $['agentDetail.configure.clearSessionConfirm.title'])}
          </AlertDialogTitle>
          <AlertDialogDescription>
            {t(($) => $['agentDetail.configure.clearSessionConfirm.description'])}
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancelButton disabled={confirmDisabled || isConfirming}>
            {tCommon(($) => $['operation.cancel'])}
          </AlertDialogCancelButton>
          <AlertDialogConfirmButton
            disabled={confirmDisabled}
            loading={isConfirming}
            onClick={handleConfirm}
          >
            {tCommon(($) => $['operation.confirm'])}
          </AlertDialogConfirmButton>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
