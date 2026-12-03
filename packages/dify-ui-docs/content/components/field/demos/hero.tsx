import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Input } from '@langgenius/dify-ui/input'

export function FieldHeroDemo() {
  return (
    <div className="w-full max-w-96 overflow-hidden rounded-xl border border-divider-subtle bg-components-panel-bg">
      <div className="border-b border-divider-subtle px-5 py-3">
        <p className="system-sm-semibold text-text-primary">API extension</p>
        <p className="mt-0.5 system-xs-regular text-text-tertiary">
          Connect an external HTTP service to this workspace.
        </p>
      </div>
      <div className="p-5">
        <Field name="endpoint" validationMode="onBlur">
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
          <FieldError match="typeMismatch">Enter a full URL, starting with https://.</FieldError>
        </Field>
      </div>
    </div>
  )
}
