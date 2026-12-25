import type { SheetHandle, SheetProps } from '@langgenius/dify-ui/sheet'
import type { ReactNode, Ref } from 'react'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  createAlertDialogHandle,
} from '@langgenius/dify-ui/alert-dialog'
import { Sheet, SheetContent } from '@langgenius/dify-ui/sheet'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'

/** What the sheet reads from the editor mounted in it. */
export type EditorRefs = {
  /** Answers whether the draft can be closed. */
  closeStateRef: Ref<{ isDirty: boolean; isSaving: boolean }>
  /** Takes focus when the sheet opens. The sheet picks a target when it is not attached. */
  initialFocusRef: Ref<HTMLInputElement>
}

/**
 * The one sheet a list opens its items in. The draft lives in the content, so it ends with the
 * session. The root cancels a close that would lose an unsaved or saving draft, and reports only the
 * changes that go through to `onOpenChange`.
 */
export function EditorSheet<Payload>({
  handle,
  onOpenChange,
  children,
}: Pick<SheetProps<Payload>, 'onOpenChange'> & {
  handle: SheetHandle<Payload>
  children: (payload: Payload, refs: EditorRefs) => ReactNode
}) {
  const { t } = useTranslation(['permission'])
  const closeStateRef = useRef<{ isDirty: boolean; isSaving: boolean }>(null)
  const initialFocusRef = useRef<HTMLInputElement>(null)
  const [discardHandle] = useState(() => createAlertDialogHandle())
  const handleOpenChange: SheetProps<Payload>['onOpenChange'] = (open, eventDetails) => {
    const state = closeStateRef.current
    if (!open && eventDetails.reason !== 'imperative-action' && state) {
      if (state.isSaving || state.isDirty) eventDetails.cancel()
      if (state.isDirty && !state.isSaving) discardHandle.open(null)
    }
    if (!eventDetails.isCanceled) onOpenChange?.(open, eventDetails)
  }

  return (
    <Sheet<Payload> handle={handle} onOpenChange={handleOpenChange}>
      {({ payload }) => (
        <SheetContent className="w-160" initialFocus={() => initialFocusRef.current ?? true}>
          {payload !== undefined && children(payload, { closeStateRef, initialFocusRef })}
          <AlertDialog handle={discardHandle}>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>{t(($) => $['discard.title'])}</AlertDialogTitle>
                <AlertDialogDescription>
                  {t(($) => $['discard.description'])}
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancelButton>
                  {t(($) => $['discard.keepEditing'])}
                </AlertDialogCancelButton>
                <AlertDialogConfirmButton
                  onClick={() => {
                    discardHandle.close()
                    handle.close()
                  }}
                >
                  {t(($) => $['discard.confirm'])}
                </AlertDialogConfirmButton>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        </SheetContent>
      )}
    </Sheet>
  )
}
