import type { AlertDialogActions } from '@langgenius/dify-ui/alert-dialog'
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
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'
import * as React from 'react'

const workspaceName = 'Acme Support'

function WorkspaceNameConfirmation() {
  const [value, setValue] = React.useState('')

  return (
    <React.Fragment>
      <AlertDialogBody>
        <Field name="confirmation">
          <FieldLabel>
            Type <span className="font-semibold text-text-primary">{workspaceName}</span> to confirm
          </FieldLabel>
          <Input
            autoComplete="off"
            placeholder="Enter workspace name"
            spellCheck={false}
            value={value}
            onValueChange={setValue}
          />
        </Field>
      </AlertDialogBody>
      <AlertDialogFooter>
        <AlertDialogCancelButton>Cancel</AlertDialogCancelButton>
        <AlertDialogConfirmButton type="submit" disabled={value !== workspaceName}>
          Delete workspace
        </AlertDialogConfirmButton>
      </AlertDialogFooter>
    </React.Fragment>
  )
}

export function AlertDialogTypeToConfirmDemo() {
  const actionsRef = React.useRef<AlertDialogActions>(null)

  return (
    <AlertDialog actionsRef={actionsRef}>
      <AlertDialogTrigger render={<Button variant="secondary" tone="destructive" />}>
        Delete workspace
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Delete the {workspaceName} workspace?</AlertDialogTitle>
          <AlertDialogDescription>
            All apps, knowledge bases and members are removed. This cannot be undone.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <Form className="contents" onFormSubmit={() => actionsRef.current?.close()}>
          <WorkspaceNameConfirmation />
        </Form>
      </AlertDialogContent>
    </AlertDialog>
  )
}
