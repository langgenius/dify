import { Field, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { Input } from '@langgenius/dify-ui/input'

export function FieldsetSectionDemo() {
  return (
    <Fieldset className="grid w-full max-w-md grid-cols-1 items-start gap-3.5 sm:grid-cols-[1fr_8rem]">
      <FieldsetLegend className="sm:col-span-2">HTTP proxy</FieldsetLegend>
      <Field name="proxyHost" validationMode="onBlur">
        <FieldLabel>Host</FieldLabel>
        <Input
          required
          defaultValue="proxy.internal.example.com"
          placeholder="proxy.example.com"
          autoComplete="off"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
        />
        <FieldError match="valueMissing">Enter a host.</FieldError>
      </Field>
      <Field
        name="proxyPort"
        validationMode="onBlur"
        validate={(value) => {
          const raw = typeof value === 'string' ? value.trim() : ''
          if (!raw) return 'Enter a port.'
          if (!/^\d+$/.test(raw)) return 'Use digits only.'
          const port = Number(raw)
          if (port < 1 || port > 65535) return 'Use a port from 1 to 65535.'
          return null
        }}
      >
        <FieldLabel>Port</FieldLabel>
        <Input inputMode="numeric" defaultValue="3128" placeholder="e.g. 8080" autoComplete="off" />
        <FieldError />
      </Field>
    </Fieldset>
  )
}
