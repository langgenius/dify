import type { SheetHandle } from '@langgenius/dify-ui/sheet'
import type { ReactNode } from 'react'
import { Sheet, SheetContent } from '@langgenius/dify-ui/sheet'
import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'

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
  const coversList = useMediaQuery('(width < 80rem)', {})

  return (
    <Sheet<Payload> handle={handle} modal={coversList} disablePointerDismissal={!coversList}>
      {({ payload }) => (
        <SheetContent className="w-160">{payload !== undefined && children(payload)}</SheetContent>
      )}
    </Sheet>
  )
}
