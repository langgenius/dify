import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'

export function CheckboxDisabledDemo() {
  return (
    <div className="flex w-full max-w-80 flex-col gap-3">
      <Field name="allowSignUp" disabled>
        <FieldLabel className="flex items-start gap-2">
          <Checkbox className="mt-0.5" />
          Allow members to sign up with email
        </FieldLabel>
        <FieldDescription className="ps-6">
          Your workspace signs in through SSO only.
        </FieldDescription>
      </Field>
      <Field name="auditLog" disabled>
        <FieldLabel className="flex items-start gap-2">
          <Checkbox defaultChecked className="mt-0.5" />
          Keep an audit log of workspace changes
        </FieldLabel>
        <FieldDescription className="ps-6">Required by your Enterprise plan.</FieldDescription>
      </Field>
    </div>
  )
}
