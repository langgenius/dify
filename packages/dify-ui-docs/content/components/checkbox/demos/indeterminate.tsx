import { Button } from '@langgenius/dify-ui/button'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import * as React from 'react'

type GrantState = boolean | 'mixed'

export function CheckboxIndeterminateDemo() {
  const [grant, setGrant] = React.useState<GrantState>('mixed')

  return (
    <div className="flex w-full max-w-80 flex-col items-start gap-3">
      <Field name="grantEditorRole" className="w-full">
        <FieldLabel className="flex items-start gap-2">
          <Checkbox
            className="mt-0.5"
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
      <Button
        size="small"
        disabled={grant === 'mixed'}
        onClick={() => setGrant('mixed')}
        className="ms-6"
      >
        Reset to mixed
      </Button>
    </div>
  )
}
