import { Alert, AlertDescription } from '@langgenius/dify-ui/alert'
import { Button } from '@langgenius/dify-ui/button'
import {
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@langgenius/dify-ui/dialog'
import * as React from 'react'

function archiveApp({ fail }: { fail: boolean }) {
  return new Promise<void>((resolve, reject) => {
    setTimeout(() => (fail ? reject(new Error('Archive failed')) : resolve()), 1200)
  })
}

export function DialogAsyncCloseDemo() {
  const [open, setOpen] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const [isPending, startTransition] = React.useTransition()

  return (
    <Dialog
      open={open}
      onOpenChange={(nextOpen, details) => {
        if (!nextOpen && isPending) {
          details.cancel()
          return
        }
        if (nextOpen) setError(null)
        setOpen(nextOpen)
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
        {error && (
          <DialogBody>
            <Alert type="error">
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          </DialogBody>
        )}
        <DialogFooter>
          <DialogClose render={<Button disabled={isPending} />}>Cancel</DialogClose>
          <Button
            variant="primary"
            loading={isPending}
            onClick={() => {
              startTransition(async () => {
                try {
                  // The first attempt fails so the demo shows the retry path.
                  await archiveApp({ fail: error === null })
                  startTransition(() => setOpen(false))
                } catch {
                  startTransition(() => setError('The app could not be archived. Try again.'))
                }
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
