import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'
import * as React from 'react'

export function FormValidationModeDemo() {
  const [invitedEmail, setInvitedEmail] = React.useState<string>()

  return (
    <Form<{ email: string; displayName: string }>
      aria-label="Invite member"
      validationMode="onBlur"
      className="grid w-80 gap-4"
      onFormSubmit={(values) => setInvitedEmail(values.email)}
    >
      <Field name="email">
        <FieldLabel>Email</FieldLabel>
        <Input type="email" required placeholder="name@example.com" autoComplete="off" />
        <FieldError match="valueMissing">Enter an email address.</FieldError>
        <FieldError match="typeMismatch">Enter an email address like name@example.com.</FieldError>
      </Field>
      <Field name="displayName">
        <FieldLabel>Display name</FieldLabel>
        <Input required maxLength={30} autoComplete="off" />
        <FieldError match="valueMissing">Enter a display name.</FieldError>
      </Field>
      <div className="flex items-center justify-between gap-3">
        <span role="status" className="truncate system-xs-regular text-text-tertiary">
          {invitedEmail ? `Invitation sent to ${invitedEmail}` : ''}
        </span>
        <Button type="submit" variant="primary">
          Send invite
        </Button>
      </div>
    </Form>
  )
}
