import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import * as React from 'react'

type GrantState = boolean | 'mixed'

export function CheckboxIndeterminateDemo() {
  const [grant, setGrant] = React.useState<GrantState>('mixed')

  return (
    <Field name="grantEditorRole" className="w-80">
      <FieldLabel className="flex items-center gap-2">
        <Checkbox
          checked={grant === true}
          indeterminate={grant === 'mixed'}
          onCheckedChange={setGrant}
        />
        Grant the editor role to all members
      </FieldLabel>
      <FieldDescription className="ps-6">
        {grant === 'mixed'
          ? '3 of 8 members already have the editor role.'
          : grant
            ? 'All 8 members get the editor role.'
            : 'No member gets the editor role.'}
      </FieldDescription>
    </Field>
  )
}
