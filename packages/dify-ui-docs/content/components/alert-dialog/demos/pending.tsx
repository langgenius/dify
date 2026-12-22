import { Alert, AlertTitle } from '@langgenius/dify-ui/alert'
import {
  AlertDialog,
  AlertDialogBody,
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
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { Switch } from '@langgenius/dify-ui/switch'
import * as React from 'react'

function revokeApiKey(fail: boolean, signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    const timer = setTimeout(() => {
      if (fail) reject(new Error('The request timed out.'))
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

export function AlertDialogPendingDemo() {
  const [failNextRequest, setFailNextRequest] = React.useState(true)
  const [open, setOpen] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const [isPending, startTransition] = React.useTransition()
  const controllerRef = React.useRef<AbortController | null>(null)
  const confirmLabelId = React.useId()

  React.useEffect(() => () => controllerRef.current?.abort(), [])

  return (
    <div className="flex flex-col items-center gap-4">
      <AlertDialog
        open={open}
        onOpenChange={(nextOpen, details) => {
          if (!nextOpen && isPending) details.cancel()
          else setOpen(nextOpen)
        }}
        onOpenChangeComplete={(nextOpen) => {
          if (!nextOpen) setError(null)
        }}
      >
        <AlertDialogTrigger render={<Button variant="secondary" tone="destructive" />}>
          Revoke API key
        </AlertDialogTrigger>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Revoke the production API key?</AlertDialogTitle>
            <AlertDialogDescription>
              Requests signed with this key start failing as soon as it is revoked.
            </AlertDialogDescription>
          </AlertDialogHeader>
          {error && (
            <AlertDialogBody>
              <Alert type="error">
                <AlertTitle>{error} Try again.</AlertTitle>
              </Alert>
            </AlertDialogBody>
          )}
          <AlertDialogFooter>
            <AlertDialogCancelButton disabled={isPending}>Cancel</AlertDialogCancelButton>
            <AlertDialogConfirmButton
              loading={isPending}
              aria-labelledby={confirmLabelId}
              onClick={() => {
                setError(null)
                controllerRef.current?.abort()
                const controller = new AbortController()
                controllerRef.current = controller

                startTransition(async () => {
                  try {
                    await revokeApiKey(failNextRequest, controller.signal)
                    startTransition(() => setOpen(false))
                  } catch (cause) {
                    if (cause instanceof DOMException && cause.name === 'AbortError') return
                    startTransition(() => {
                      setFailNextRequest(false)
                      setError(cause instanceof Error ? cause.message : 'Something went wrong.')
                    })
                  }
                })
              }}
            >
              <span id={confirmLabelId}>{isPending ? 'Revoking…' : 'Revoke'}</span>
            </AlertDialogConfirmButton>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
      <Field name="failNextRequest">
        <FieldLabel className="flex items-center gap-2 system-xs-medium text-text-secondary">
          <Switch checked={failNextRequest} onCheckedChange={setFailNextRequest} />
          Fail the next request
        </FieldLabel>
      </Field>
    </div>
  )
}
