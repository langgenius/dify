import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import { Switch } from '@langgenius/dify-ui/switch'

export function SwitchDisabledDemo() {
  return (
    <div className="flex w-full max-w-sm flex-col divide-y divide-divider-subtle">
      <Field name="ssoEnforced" disabled className="gap-0.5 pb-3">
        <FieldLabel className="flex w-full items-center justify-between gap-4">
          Enforce SSO sign-in
          <Switch defaultChecked />
        </FieldLabel>
        <FieldDescription>Only workspace owners can change this setting.</FieldDescription>
      </Field>
      <Field name="memberInvites" disabled className="gap-0.5 pt-3">
        <FieldLabel className="flex w-full items-center justify-between gap-4">
          Invite members by email
          <Switch defaultChecked={false} />
        </FieldLabel>
        <FieldDescription>Available on the Team plan.</FieldDescription>
      </Field>
    </div>
  )
}
