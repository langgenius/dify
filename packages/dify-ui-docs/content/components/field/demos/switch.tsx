import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import { Switch } from '@langgenius/dify-ui/switch'

export function FieldSwitchDemo() {
  return (
    <Field name="citations" className="w-full max-w-96 gap-0.5">
      <FieldLabel className="flex w-full items-center justify-between gap-4">
        Show citations
        <Switch defaultChecked />
      </FieldLabel>
      <FieldDescription>Lists the knowledge sources under each answer.</FieldDescription>
    </Field>
  )
}
