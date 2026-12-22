import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'
import * as React from 'react'

type WebhookSettingsValues = {
  webhookUrl: string
  notifyEmail: string
}

export function InputValidationDemo() {
  const [saved, setSaved] = React.useState(false)

  return (
    <Form<WebhookSettingsValues>
      aria-label="Webhook settings"
      className="grid w-full max-w-80 gap-4"
      onChange={() => {
        if (saved) setSaved(false)
      }}
      onFormSubmit={() => setSaved(true)}
    >
      <Field name="webhookUrl">
        <FieldLabel>Webhook URL</FieldLabel>
        <Input
          type="url"
          required
          autoCapitalize="none"
          autoComplete="off"
          autoCorrect="off"
          placeholder="https://example.com/hooks/dify"
          spellCheck={false}
        />
        <FieldDescription>Receives a POST request when a workflow run finishes.</FieldDescription>
        <FieldError match="valueMissing">Webhook URL is required.</FieldError>
        <FieldError match="typeMismatch">
          Enter a valid URL, such as https://example.com/hooks/dify.
        </FieldError>
      </Field>
      <Field name="notifyEmail">
        <FieldLabel>Notification email</FieldLabel>
        <Input
          type="email"
          placeholder="name@company.com"
          autoCapitalize="none"
          autoComplete="email"
          autoCorrect="off"
          spellCheck={false}
        />
        <FieldError match="typeMismatch">Enter a valid email address.</FieldError>
      </Field>
      <div className="flex items-center justify-between gap-3">
        <span role="status" className="min-w-0 truncate system-xs-regular text-text-success">
          {saved ? 'Webhook settings saved' : ''}
        </span>
        <Button type="submit" variant="primary" className="shrink-0">
          Save
        </Button>
      </div>
    </Form>
  )
}
