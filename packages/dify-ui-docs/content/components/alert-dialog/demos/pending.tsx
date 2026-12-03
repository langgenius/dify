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

function revokeApiKey(fail: boolean) {
  return new Promise<void>((resolve, reject) => {
    setTimeout(() => (fail ? reject(new Error('The request timed out.')) : resolve()), 1200)
  })
}

export function AlertDialogPendingDemo() {
  const [failNextRequest, setFailNextRequest] = React.useState(true)
  const [open, setOpen] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const [isPending, startTransition] = React.useTransition()
  const confirmLabelId = React.useId()

  return (
    <div className="flex flex-wrap items-center gap-4">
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
                startTransition(async () => {
                  try {
                    await revokeApiKey(failNextRequest)
                    setOpen(false)
                  } catch (cause) {
                    setFailNextRequest(false)
                    setError(cause instanceof Error ? cause.message : 'Something went wrong.')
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
        <FieldLabel className="flex items-center gap-2">
          <Switch checked={failNextRequest} onCheckedChange={setFailNextRequest} />
          Fail the next request
        </FieldLabel>
      </Field>
    </div>
  )
}
