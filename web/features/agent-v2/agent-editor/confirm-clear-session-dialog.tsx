'use client'

import type { ReactNode } from 'react'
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

export function ClearSessionConfirmDialogContent({
  confirmDisabled = false,
  isConfirming = false,
  title,
  onConfirm,
}: {
  confirmDisabled?: boolean
  isConfirming?: boolean
  title?: ReactNode
  onConfirm: () => void
}) {
  const { t } = useTranslation(['agentV2'])
  const { t: tCommon } = useTranslation(['common'])

  return (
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
          onClick={onConfirm}
        >
          {tCommon(($) => $['operation.confirm'])}
        </AlertDialogConfirmButton>
      </AlertDialogFooter>
    </AlertDialogContent>
  )
}
