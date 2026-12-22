import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import { Switch, SwitchSkeleton } from '@langgenius/dify-ui/switch'

export function SwitchSkeletonDemo() {
  return (
    <div className="flex w-full max-w-sm flex-col divide-y divide-divider-subtle">
      <Field name="citations" className="gap-0.5 pb-3">
        <FieldLabel className="flex w-full items-center justify-between gap-4">
          Citations
          <Switch defaultChecked />
        </FieldLabel>
        <FieldDescription>Show the knowledge sources behind each answer.</FieldDescription>
      </Field>
      <div className="grid gap-0.5 pt-3">
        <div className="flex items-center justify-between gap-4">
          <span className="py-1 system-sm-medium text-text-secondary">Speech to text</span>
          <SwitchSkeleton aria-hidden="true" className="animate-pulse motion-reduce:animate-none" />
        </div>
        <p className="py-0.5 body-xs-regular text-text-tertiary">Loading saved setting…</p>
      </div>
    </div>
  )
}
