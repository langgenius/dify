import type { AlertDialogActions } from '@langgenius/dify-ui/alert-dialog'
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
import { Button } from '@langgenius/dify-ui/button'
import * as React from 'react'

export function AlertDialogHeroDemo() {
  const actionsRef = React.useRef<AlertDialogActions>(null)

  return (
    <div className="flex w-full max-w-md flex-wrap items-center justify-between gap-3 rounded-xl border border-divider-subtle bg-components-panel-bg px-4 py-3.5">
      <div className="min-w-0">
        <p className="truncate system-sm-semibold text-text-primary">Product docs</p>
        <p className="system-xs-regular text-text-tertiary tabular-nums">
          42 documents · 1,280 chunks
        </p>
      </div>
      <AlertDialog actionsRef={actionsRef}>
        <AlertDialogTrigger render={<Button variant="secondary" tone="destructive" />}>
          Delete knowledge base
        </AlertDialogTrigger>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete this knowledge base?</AlertDialogTitle>
            <AlertDialogDescription>
              Its documents and embeddings are removed, and apps that retrieve from it stop finding
              results. This cannot be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancelButton>Cancel</AlertDialogCancelButton>
            <AlertDialogConfirmButton onClick={() => actionsRef.current?.close()}>
              Delete
            </AlertDialogConfirmButton>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
