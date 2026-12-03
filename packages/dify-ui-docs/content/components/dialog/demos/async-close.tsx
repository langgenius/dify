import { Button } from '@langgenius/dify-ui/button'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@langgenius/dify-ui/dialog'
import * as React from 'react'

function archiveApp() {
  return new Promise<void>((resolve) => {
    setTimeout(resolve, 1200)
  })
}

export function DialogAsyncCloseDemo() {
  const [open, setOpen] = React.useState(false)
  const [isPending, startTransition] = React.useTransition()

  return (
    <Dialog
      open={open}
      onOpenChange={(nextOpen, details) => {
        if (!nextOpen && isPending) details.cancel()
        else setOpen(nextOpen)
      }}
    >
      <DialogTrigger render={<Button />}>Archive app</DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Archive this app?</DialogTitle>
          <DialogDescription>
            The app stops serving requests. You can restore it from the archive at any time.
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <DialogClose render={<Button disabled={isPending} />}>Cancel</DialogClose>
          <Button
            variant="primary"
            loading={isPending}
            onClick={() => {
              startTransition(async () => {
                await archiveApp()
                setOpen(false)
              })
            }}
          >
            Archive
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
