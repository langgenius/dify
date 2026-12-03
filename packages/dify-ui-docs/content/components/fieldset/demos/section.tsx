import { Field, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { Input } from '@langgenius/dify-ui/input'

export function FieldsetSectionDemo() {
  return (
    <div className="w-full max-w-md rounded-xl border border-divider-subtle bg-components-panel-bg p-5">
      <Fieldset className="grid grid-cols-1 gap-3.5 sm:grid-cols-[1fr_6.5rem]">
        <FieldsetLegend className="sm:col-span-2">HTTP proxy</FieldsetLegend>
        <Field name="proxyHost" validationMode="onBlur">
          <FieldLabel>Host</FieldLabel>
          <Input
            required
            defaultValue="proxy.internal.example.com"
            autoComplete="off"
            autoCapitalize="none"
            autoCorrect="off"
            spellCheck={false}
          />
          <FieldError match="valueMissing">Enter a host.</FieldError>
        </Field>
        <Field name="proxyPort" validationMode="onBlur">
          <FieldLabel>Port</FieldLabel>
          <Input
            required
            inputMode="numeric"
            pattern="[0-9]{1,5}"
            defaultValue="3128"
            autoComplete="off"
          />
          <FieldError match="valueMissing">Enter a port.</FieldError>
          <FieldError match="patternMismatch">Digits only.</FieldError>
        </Field>
      </Fieldset>
    </div>
  )
}
