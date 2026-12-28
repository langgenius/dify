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
  const [saved, setSaved] = React.useState<AppSettingsValues | null>(null)

  return (
    <Form<AppSettingsValues>
      aria-label="App settings"
      className="grid w-full max-w-96 gap-4"
      onChange={() => {
        if (saved) setSaved(null)
      }}
      onFormSubmit={(values) => setSaved(values)}
    >
      <Field name="appName">
        <FieldLabel>App name</FieldLabel>
        <Input
          required
          defaultValue="Customer support bot"
          placeholder="e.g. Research agent"
          autoComplete="off"
        />
        <FieldError match="valueMissing">Enter an app name.</FieldError>
      </Field>
      <Field name="description">
        <FieldLabel>Description</FieldLabel>
        <Textarea
          rows={2}
          defaultValue="Answers billing and plan questions from the help center."
          placeholder="e.g. Summarizes support tickets and suggests replies."
        />
        <FieldDescription>Optional summary visible to workspace members.</FieldDescription>
      </Field>
      <div className="flex justify-end">
        <Button type="submit" variant="primary">
          Save changes
        </Button>
      </div>
      <p
        role="status"
        className={
          saved ? 'min-w-0 system-xs-regular wrap-break-word text-text-tertiary' : 'sr-only'
        }
      >
        {saved
          ? saved.description.trim()
            ? `Saved ${saved.appName} — ${saved.description.trim()}`
            : `Saved ${saved.appName}`
          : ''}
      </p>
    </Form>
  )
}
