import { Alert, AlertDescription } from '@langgenius/dify-ui/alert'
import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import {
  PasswordField,
  PasswordFieldInput,
  PasswordFieldToggle,
} from '@langgenius/dify-ui/password-field'
import * as React from 'react'

type PasswordValues = {
  currentPassword: string
  newPassword: string
}

async function changePassword(values: PasswordValues) {
  await new Promise((resolve) => setTimeout(resolve, 800))
  if (values.currentPassword === 'incorrect') return { code: 'wrong_password' as const }
  return { code: 'ok' as const }
}

export function PasswordFieldFormDemo() {
  const [errors, setErrors] = React.useState<Record<string, string>>({})
  const [status, setStatus] = React.useState<'idle' | 'saving' | 'saved' | 'failed'>('idle')

  async function submit(values: PasswordValues) {
    if (status === 'saving') return
    setStatus('saving')
    try {
      const result = await changePassword(values)
      if (result.code === 'wrong_password') {
        setErrors({ currentPassword: 'The current password is incorrect.' })
        setStatus('idle')
        return
      }
      setErrors({})
      setStatus('saved')
    } catch {
      setStatus('failed')
    }
  }

  return (
    <Form<PasswordValues>
      aria-label="Change password"
      className="flex w-80 flex-col gap-4"
      errors={errors}
      onChange={() => {
        if (status === 'saved') setStatus('idle')
      }}
      onFormSubmit={(values) => void submit(values)}
    >
      <input
        type="text"
        name="username"
        autoComplete="username"
        defaultValue="alex@example.com"
        readOnly
        hidden
      />
      <Field
        name="currentPassword"
        validate={(value) => (value ? null : 'Enter your current password.')}
      >
        <FieldLabel>Current password</FieldLabel>
        <PasswordField>
          <PasswordFieldInput autoComplete="current-password" />
          <PasswordFieldToggle aria-label="Show password" />
        </PasswordField>
        <FieldError />
      </Field>
      <Field name="newPassword">
        <FieldLabel>New password</FieldLabel>
        <PasswordField>
          <PasswordFieldInput autoComplete="new-password" required minLength={8} />
          <PasswordFieldToggle aria-label="Show password" />
        </PasswordField>
        <FieldDescription>At least 8 characters.</FieldDescription>
        <FieldError match="valueMissing">Enter a new password.</FieldError>
        <FieldError match="tooShort">Use at least 8 characters.</FieldError>
      </Field>
      {status === 'failed' && (
        <Alert type="error">
          <AlertDescription>Could not change the password. Try again.</AlertDescription>
        </Alert>
      )}
      <div className="flex items-center gap-3">
        <Button type="submit" variant="primary" loading={status === 'saving'}>
          Change password
        </Button>
        <span role="status" className="system-xs-regular text-text-success">
          {status === 'saved' ? 'Password changed' : ''}
        </span>
      </div>
    </Form>
  )
}
