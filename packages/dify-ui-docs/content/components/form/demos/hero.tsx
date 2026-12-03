import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'
import { Textarea } from '@langgenius/dify-ui/textarea'
import * as React from 'react'

type AppSettingsValues = {
  appName: string
  description: string
}

export function FormHeroDemo() {
  const [savedName, setSavedName] = React.useState('Customer support bot')
  const headingId = React.useId()

  return (
    <Form<AppSettingsValues>
      aria-labelledby={headingId}
      className="w-full max-w-96 overflow-hidden rounded-xl border border-divider-subtle bg-components-panel-bg"
      onFormSubmit={(values) => setSavedName(values.appName)}
    >
      <div className="border-b border-divider-subtle px-5 py-3.5">
        <p id={headingId} className="system-md-semibold text-text-primary">
          App settings
        </p>
        <p className="mt-0.5 system-xs-regular text-text-tertiary">
          Shown in the studio list and published web app header.
        </p>
      </div>
      <div className="grid gap-4 p-5">
        <Field name="appName">
          <FieldLabel>App name</FieldLabel>
          <Input required defaultValue={savedName} autoComplete="off" />
          <FieldError match="valueMissing">Enter an app name.</FieldError>
        </Field>
        <Field name="description">
          <FieldLabel>Description</FieldLabel>
          <Textarea
            rows={2}
            defaultValue="Answers billing and plan questions from the help center."
          />
          <FieldDescription>Optional summary visible to workspace members.</FieldDescription>
        </Field>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-divider-subtle bg-background-section px-5 py-3">
        <span role="status" className="min-w-0 truncate system-xs-regular text-text-tertiary">
          Saved as {savedName}
        </span>
        <Button type="submit" variant="primary">
          Save changes
        </Button>
      </div>
    </Form>
  )
}
