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

export function PasswordFieldFormDemo() {
  const [errors, setErrors] = React.useState<Record<string, string>>({})
  const [status, setStatus] = React.useState<'idle' | 'saving' | 'saved'>('idle')
  const timerRef = React.useRef<number | null>(null)

  React.useEffect(() => {
    return () => {
      if (timerRef.current !== null) window.clearTimeout(timerRef.current)
    }
  }, [])

  function submit(values: PasswordValues) {
    if (status === 'saving') return
    setStatus('saving')
    timerRef.current = window.setTimeout(() => {
      timerRef.current = null
      if (values.currentPassword === 'incorrect') {
        setErrors({ currentPassword: 'The current password is incorrect.' })
        setStatus('idle')
        return
      }
      setErrors({})
      setStatus('saved')
    }, 800)
  }

  return (
    <Form<PasswordValues>
      aria-label="Change password"
      className="flex w-full max-w-80 flex-col gap-4"
      errors={errors}
      onChange={() => {
        if (status === 'saved') setStatus('idle')
      }}
      onFormSubmit={submit}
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
          <PasswordFieldInput autoComplete="current-password" placeholder="Case-sensitive" />
          <PasswordFieldToggle aria-label="Show current password" />
        </PasswordField>
        <FieldError />
      </Field>
      <Field name="newPassword">
        <FieldLabel>New password</FieldLabel>
        <PasswordField>
          <PasswordFieldInput
            autoComplete="new-password"
            required
            minLength={8}
            placeholder="At least 8 characters"
          />
          <PasswordFieldToggle aria-label="Show new password" />
        </PasswordField>
        <FieldDescription>At least 8 characters.</FieldDescription>
        <FieldError match="valueMissing">Enter a new password.</FieldError>
        <FieldError match="tooShort">Use at least 8 characters.</FieldError>
      </Field>
      <div className="flex items-center justify-between gap-3">
        <span role="status" className="min-w-0 truncate system-xs-regular text-text-success">
          {status === 'saved' ? 'Password changed' : ''}
        </span>
        <Button type="submit" variant="primary" loading={status === 'saving'} className="shrink-0">
          Change password
        </Button>
      </div>
    </Form>
  )
}
