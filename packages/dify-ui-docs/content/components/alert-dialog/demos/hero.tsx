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
  )
}
