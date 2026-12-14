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
  DialogHeaderCloseButton,
  DialogTitle,
  DialogTrigger,
} from '@langgenius/dify-ui/dialog'
import { Field, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'
import * as React from 'react'

function saveAppName(fail: boolean, signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    const timer = setTimeout(() => {
      if (fail) reject(new Error('Could not save changes. Try again.'))
      else resolve()
    }, 1000)

    signal.addEventListener(
      'abort',
      () => {
        clearTimeout(timer)
        reject(new DOMException('Aborted', 'AbortError'))
      },
      { once: true },
    )
  })
}

export function DialogAsyncCloseDemo() {
  const [open, setOpen] = React.useState(false)
  const [appName, setAppName] = React.useState('Customer support bot')
  const [error, setError] = React.useState<string | null>(null)
  const [isPending, startTransition] = React.useTransition()
  const controllerRef = React.useRef<AbortController | null>(null)
  const saveLabelId = React.useId()

  React.useEffect(() => () => controllerRef.current?.abort(), [])

  return (
    <Dialog
      open={open}
      onOpenChange={(nextOpen, details) => {
        if (!nextOpen && isPending) {
          details.cancel()
          return
        }
        setOpen(nextOpen)
      }}
      onOpenChangeComplete={(nextOpen) => {
        if (!nextOpen) setError(null)
      }}
    >
      <DialogTrigger render={<Button />}>Rename app</DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Rename app</DialogTitle>
          <DialogDescription>
            Changes appear across your workspace and service API logs.
          </DialogDescription>
          <DialogHeaderCloseButton aria-label="Close dialog" disabled={isPending} />
        </DialogHeader>
        <Form
          className="contents"
          onFormSubmit={(values) => {
            const nextName = String(values.name ?? '').trim()
            if (!nextName) return
            // The first attempt per open fails so the demo shows the retry path.
            const shouldFail = error === null
            setError(null)
            controllerRef.current?.abort()
            const controller = new AbortController()
            controllerRef.current = controller

            startTransition(async () => {
              try {
                await saveAppName(shouldFail, controller.signal)
                startTransition(() => {
                  setAppName(nextName)
                  setOpen(false)
                })
              } catch (cause) {
                if (cause instanceof DOMException && cause.name === 'AbortError') return
                startTransition(() =>
                  setError(
                    cause instanceof Error ? cause.message : 'Could not save changes. Try again.',
                  ),
                )
              }
            })
          }}
        >
          <DialogBody className="flex flex-col gap-3">
            <Field name="name" disabled={isPending}>
              <FieldLabel>App name</FieldLabel>
              <Input required defaultValue={appName} placeholder="e.g. Research agent" />
              <FieldError match="valueMissing">Enter an app name.</FieldError>
            </Field>
            {error && (
              <Alert type="error">
                <AlertDescription>{error}</AlertDescription>
              </Alert>
            )}
          </DialogBody>
          <DialogFooter>
            <DialogClose render={<Button disabled={isPending} />}>Cancel</DialogClose>
            <Button
              type="submit"
              variant="primary"
              loading={isPending}
              aria-labelledby={saveLabelId}
            >
              <span id={saveLabelId}>{isPending ? 'Saving…' : 'Save'}</span>
            </Button>
          </DialogFooter>
        </Form>
      </DialogContent>
    </Dialog>
  )
}
