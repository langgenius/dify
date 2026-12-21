import type { AlertDialogActions } from '@langgenius/dify-ui/alert-dialog'
import type { DialogActions } from '@langgenius/dify-ui/dialog'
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
import {
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
  DialogTrigger,
} from '@langgenius/dify-ui/dialog'
import * as React from 'react'

export function DialogNestedDemo() {
  const dialogActionsRef = React.useRef<DialogActions>(null)
  const confirmActionsRef = React.useRef<AlertDialogActions>(null)

  return (
    <Dialog actionsRef={dialogActionsRef}>
      <DialogTrigger render={<Button />}>View album</DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Summer trip</DialogTitle>
          <DialogHeaderCloseButton aria-label="Close album" />
        </DialogHeader>
        <DialogBody>
          <dl className="flex flex-col divide-y divide-divider-subtle system-sm-regular">
            <div className="flex justify-between gap-6 py-3">
              <dt className="text-text-tertiary">Photos</dt>
              <dd className="text-text-primary">48</dd>
            </div>
            <div className="flex justify-between gap-6 py-3">
              <dt className="text-text-tertiary">Videos</dt>
              <dd className="text-text-primary">6</dd>
            </div>
            <div className="flex justify-between gap-6 py-3">
              <dt className="text-text-tertiary">Shared with</dt>
              <dd className="text-text-primary">3 people</dd>
            </div>
            <div className="flex justify-between gap-6 py-3">
              <dt className="text-text-tertiary">Created</dt>
              <dd className="text-text-primary">June 12</dd>
            </div>
            <div className="flex justify-between gap-6 py-3">
              <dt className="text-text-tertiary">Last edited</dt>
              <dd className="text-text-primary">Yesterday</dd>
            </div>
          </dl>
        </DialogBody>
        <DialogFooter>
          <AlertDialog actionsRef={confirmActionsRef}>
            <AlertDialogTrigger
              render={<Button variant="secondary" tone="destructive" className="me-auto" />}
            >
              Delete
            </AlertDialogTrigger>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>Delete this album?</AlertDialogTitle>
                <AlertDialogDescription>
                  Everyone it is shared with loses access to its photos. This cannot be undone.
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancelButton>Cancel</AlertDialogCancelButton>
                <AlertDialogConfirmButton
                  onClick={() => {
                    confirmActionsRef.current?.close()
                    dialogActionsRef.current?.close()
                  }}
                >
                  Delete
                </AlertDialogConfirmButton>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
          <DialogClose render={<Button />}>Done</DialogClose>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
