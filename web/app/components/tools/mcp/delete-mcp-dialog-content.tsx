'use client'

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
import { useTranslation } from 'react-i18next'

export type DeleteMCPDialogPayload = {
  id: string
  name: string
  adjacentFocusTargets: HTMLElement[]
}

type DeleteMCPDialogContentProps = Pick<AlertDialogContentProps, 'finalFocus'> & {
  name: string
  isDeleting: boolean
  onConfirm: () => void
}

export function DeleteMCPDialogContent({
  name,
  isDeleting,
  onConfirm,
  finalFocus,
}: DeleteMCPDialogContentProps) {
  const { t } = useTranslation(['common', 'tools'])

  return (
    <AlertDialogContent finalFocus={finalFocus}>
      <AlertDialogHeader>
        <AlertDialogTitle>{t(($) => $['mcp.delete'], { ns: 'tools' })}</AlertDialogTitle>
        <AlertDialogDescription>
          {t(($) => $['mcp.deleteConfirmTitle'], { ns: 'tools', mcp: name })}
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
