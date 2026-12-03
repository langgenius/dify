import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import { Switch } from '@langgenius/dify-ui/switch'

export function FieldSwitchDemo() {
  return (
    <div className="w-full max-w-96 rounded-xl border border-divider-subtle bg-components-panel-bg px-4 py-3.5">
      <Field name="citations" className="gap-0.5">
        <FieldLabel className="flex w-full items-center justify-between gap-4">
          Show citations
          <Switch defaultChecked />
        </FieldLabel>
        <FieldDescription>Lists the knowledge sources under each answer.</FieldDescription>
      </Field>
    </div>
  )
}
