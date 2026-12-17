import {
  Field,
  FieldDescription,
  FieldError,
  FieldLabel,
  FieldValidity,
} from '@langgenius/dify-ui/field'
import { Input } from '@langgenius/dify-ui/input'

export function FieldValidityDemo() {
  return (
    <Field name="slug" validationMode="onChange" className="w-full max-w-96">
      <FieldLabel>Web app slug</FieldLabel>
      <Input
        required
        minLength={3}
        maxLength={32}
        pattern="[a-z0-9]+(?:-[a-z0-9]+)*"
        placeholder="support-bot"
        autoComplete="off"
        autoCapitalize="none"
        autoCorrect="off"
        spellCheck={false}
      />
      <FieldDescription>3 to 32 lowercase letters, digits or hyphens.</FieldDescription>
      <FieldError match="valueMissing">Enter a web app slug.</FieldError>
      <FieldError match="tooShort">Use at least 3 characters.</FieldError>
      <FieldError match="patternMismatch">
        Use lowercase letters, digits and single hyphens.
      </FieldError>
      <FieldValidity>
        {({ validity, value }) => {
          const slug = typeof value === 'string' ? value : ''
          if (!validity.valid || !slug) return null
          return (
            <p
              role="status"
              className="flex items-center gap-1.5 py-0.5 body-xs-regular text-text-success"
            >
              <span aria-hidden="true" className="i-ri-checkbox-circle-line size-3.5 shrink-0" />
              <span className="min-w-0 truncate">
                Published at <span className="font-mono">/chat/{slug}</span>
              </span>
            </p>
          )
        }}
      </FieldValidity>
    </Field>
  )
}
