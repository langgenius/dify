import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import { Input } from '@langgenius/dify-ui/input'

export function PasswordFieldTokenDemo() {
  return (
    <Field name="openaiApiKey" className="w-80">
      <FieldLabel>OpenAI API key</FieldLabel>
      <Input type="password" autoComplete="off" spellCheck={false} placeholder="sk-..." />
      <FieldDescription>Stored encrypted and used only for this workspace.</FieldDescription>
    </Field>
  )
}
