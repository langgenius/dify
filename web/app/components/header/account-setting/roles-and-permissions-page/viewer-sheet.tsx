import type { SheetHandle } from '@langgenius/dify-ui/sheet'
import type { MutationFilters } from '@tanstack/react-query'
import type { ReactNode, Ref } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import {
  Sheet,
  SheetBody,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetHeaderCloseButton,
  SheetTitle,
} from '@langgenius/dify-ui/sheet'
import { useIsMutating } from '@tanstack/react-query'
import { useImperativeHandle } from 'react'
import { useTranslation } from 'react-i18next'
import { useViewerCoversList } from './use-viewer-covers-list'

/**
 * The sheet a list shows its read-only items in. There is no draft to protect, so the list stays
 * usable and choosing another item replaces the content.
 */
export function ViewerSheet<Payload>({
  handle,
  children,
}: {
  handle: SheetHandle<Payload>
  children: (payload: Payload) => ReactNode
}) {
  const coversList = useViewerCoversList()

  return (
    <Sheet<Payload> handle={handle} modal={coversList} disablePointerDismissal={!coversList}>
      {({ payload }) => (
        <SheetContent className="w-160">{payload !== undefined && children(payload)}</SheetContent>
      )}
    </Sheet>
  )
}

/** Shows an item that can only be changed by duplicating it. */
export function ViewerContent({
  itemId,
  shownIdRef,
  title,
  description,
  hint,
  duplicationFilter,
  onDuplicate,
  children,
}: {
  itemId: string
  /** Tells the list which item is on show. */
  shownIdRef: Ref<string>
  title: string
  description?: string
  hint: string
  duplicationFilter: MutationFilters
  onDuplicate: () => void
  children: ReactNode
}) {
  const { t } = useTranslation(['common', 'permission'])
  useImperativeHandle(shownIdRef, () => itemId, [itemId])
  const isDuplicating = useIsMutating(duplicationFilter) > 0

  return (
    <>
      <SheetHeader>
        <SheetTitle>{title}</SheetTitle>
        <SheetDescription>{description}</SheetDescription>
        <SheetHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </SheetHeader>
      <SheetBody className="flex flex-col gap-4">{children}</SheetBody>
      <SheetFooter>
        <p className="me-auto system-xs-regular text-text-tertiary">{hint}</p>
        <Button loading={isDuplicating} onClick={onDuplicate}>
          {t(($) => $['common.duplicateAction'], { ns: 'permission' })}
        </Button>
      </SheetFooter>
    </>
  )
}
