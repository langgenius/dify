import type { FormProps } from '@langgenius/dify-ui/form'
import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'
import { SegmentedControl, SegmentedControlItem } from '@langgenius/dify-ui/segmented-control'
import * as React from 'react'

type ValidationMode = NonNullable<FormProps['validationMode']>

const modes: ValidationMode[] = ['onSubmit', 'onBlur', 'onChange']

export function FormValidationModeDemo() {
  const [mode, setMode] = React.useState<ValidationMode>('onBlur')
  const [invitedEmail, setInvitedEmail] = React.useState<string>()
  const modeLabelId = React.useId()

  return (
    <div className="grid w-full max-w-96 gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span id={modeLabelId} className="system-xs-medium text-text-tertiary">
          Validation mode
        </span>
        <SegmentedControl<ValidationMode>
          aria-labelledby={modeLabelId}
          value={mode}
          onValueChange={(nextMode) => {
            setMode(nextMode)
            setInvitedEmail(undefined)
          }}
        >
          {modes.map((option) => (
            <SegmentedControlItem key={option} value={option}>
              {option}
            </SegmentedControlItem>
          ))}
        </SegmentedControl>
      </div>
      <Form<{ email: string; displayName: string }>
        key={mode}
        aria-label="Invite member"
        validationMode={mode}
        className="grid gap-4"
        onChange={() => {
          if (invitedEmail) setInvitedEmail(undefined)
        }}
        onSubmitCapture={() => setInvitedEmail(undefined)}
        onFormSubmit={(values) => setInvitedEmail(values.email)}
      >
        <Field name="email">
          <FieldLabel>Email</FieldLabel>
          <Input
            type="email"
            required
            placeholder="name@example.com"
            autoComplete="off"
            autoCapitalize="none"
            autoCorrect="off"
            spellCheck={false}
          />
          <FieldError match="valueMissing">Enter an email address.</FieldError>
          <FieldError match="typeMismatch">
            Enter an email address like name@example.com.
          </FieldError>
        </Field>
        <Field name="displayName">
          <FieldLabel>Display name</FieldLabel>
          <Input required maxLength={30} placeholder="e.g. Ada Lovelace" autoComplete="off" />
          <FieldError match="valueMissing">Enter a display name.</FieldError>
        </Field>
        <div className="flex items-center justify-between gap-3">
          <span role="status" className="min-w-0 truncate system-xs-regular text-text-tertiary">
            {invitedEmail ? `Invitation sent to ${invitedEmail}` : ''}
          </span>
          <Button type="submit" variant="primary">
            Send invite
          </Button>
        </div>
      </Form>
    </div>
  )
}
