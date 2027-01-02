import type { PlanConfirmation } from './card-parts'
import type { RewriteRequest } from './review'
import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import { useState } from 'react'

/** What the page asks the reviewer to confirm before it acts. */
export type Confirmation =
  /** Turning Tidy on; `conflicts` is how the conflict-detection choice starts out. */
  | { kind: 'enable'; conflicts: boolean }
  | { kind: 'conflicts' }
  | ({ kind: 'plan' } & PlanConfirmation)
  | ({ kind: 'rewrite' } & RewriteRequest)

export function useConfirmation() {
  const [handle] = useState(() => createDialogHandle<Confirmation>())
  const [open, setOpen] = useState(false)
  return {
    handle,
    open,
    onOpenChange: setOpen,
    ask: (request: Confirmation) => handle.openWithPayload(request),
    close: () => handle.close(),
  }
}
