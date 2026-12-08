import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Input } from '@langgenius/dify-ui/input'

export function FieldHeroDemo() {
  return (
    <Field name="endpoint" validationMode="onBlur" className="w-full max-w-96">
      <FieldLabel>API endpoint</FieldLabel>
      <Input
        type="url"
        required
        placeholder="https://api.example.com/v1"
        autoComplete="off"
        autoCapitalize="none"
        autoCorrect="off"
        spellCheck={false}
      />
      <FieldDescription>Dify sends extension requests to this base URL.</FieldDescription>
      <FieldError match="valueMissing">Enter an API endpoint.</FieldError>
      <FieldError match="typeMismatch">
        Enter a valid URL, such as https://api.example.com/v1.
      </FieldError>
    </Field>
  )
}
