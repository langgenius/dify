import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'

export function InputGroupDisabledDemo() {
  return (
    <Field name="workspaceSlug" disabled className="w-full max-w-80">
      <FieldLabel>Workspace domain</FieldLabel>
      <InputGroup>
        <InputGroupInput defaultValue="acme-corp" placeholder="my-workspace" />
        <InputGroupAddon align="inline-end">.dify.app</InputGroupAddon>
      </InputGroup>
      <FieldDescription>Contact a workspace owner to change the domain.</FieldDescription>
    </Field>
  )
}
