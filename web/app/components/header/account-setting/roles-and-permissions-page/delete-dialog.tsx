import type { AlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import type { UseMutationResult } from '@tanstack/react-query'
import type { RefObject } from 'react'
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
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { useRequestErrorMessage } from '@/service/use-request-error-message'

/** Confirms deleting an item of a list. The dialog stays open until the deletion has an outcome. */
export function DeleteDialog<Item extends { id: string; name: string }>({
  handle,
  deletion,
  description,
  fallbackFocusRef,
  onDelete,
}: {
  handle: AlertDialogHandle<Item>
  deletion: Pick<UseMutationResult, 'error' | 'isPending' | 'reset'>
  description: string
  /** Takes focus once the deleted row, and the menu that opened this dialog, are gone. */
  fallbackFocusRef: RefObject<HTMLButtonElement | null>
  onDelete: (item: Item, options: { onSuccess: () => void }) => void
}) {
  const { t } = useTranslation(['common', 'permission'])
  const errorMessage = useRequestErrorMessage(deletion.error)
  const isDeletedRef = useRef(false)

  return (
    <AlertDialog
      handle={handle}
      onOpenChange={(open, details) => {
        if (open) {
          isDeletedRef.current = false
          deletion.reset()
        } else if (details.reason !== 'imperative-action' && deletion.isPending) details.cancel()
      }}
    >
      {({ payload: item }) =>
        item && (
          <AlertDialogContent
            finalFocus={() => (isDeletedRef.current ? fallbackFocusRef.current : true)}
          >
            <AlertDialogHeader>
              <AlertDialogTitle>
                {t(($) => $['role.deleteTitle'], { ns: 'permission', name: item.name })}
              </AlertDialogTitle>
              <AlertDialogDescription>{description}</AlertDialogDescription>
            </AlertDialogHeader>
            {errorMessage && (
              <AlertDialogBody>
                <p role="alert" className="text-text-destructive">
                  {errorMessage}
                </p>
              </AlertDialogBody>
            )}
            <AlertDialogFooter>
              <AlertDialogCancelButton disabled={deletion.isPending}>
                {t(($) => $['operation.cancel'], { ns: 'common' })}
              </AlertDialogCancelButton>
              <AlertDialogConfirmButton
                loading={deletion.isPending}
                onClick={() =>
                  onDelete(item, {
                    onSuccess: () => {
                      isDeletedRef.current = true
                      handle.close()
                    },
                  })
                }
              >
                {t(($) => $['operation.delete'], { ns: 'common' })}
              </AlertDialogConfirmButton>
            </AlertDialogFooter>
          </AlertDialogContent>
        )
      }
    </AlertDialog>
  )
}
