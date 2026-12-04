import { Field, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Textarea } from '@langgenius/dify-ui/textarea'
import * as React from 'react'

export function TextareaStatesDemo() {
  const [openingStatement, setOpeningStatement] = React.useState('Hi!')
  const invalidOpening = openingStatement.trim().length < 20

  return (
    <div className="grid w-full max-w-80 gap-3">
      <Field name="openingStatement" invalid={invalidOpening}>
        <FieldLabel>Opening statement</FieldLabel>
        <Textarea value={openingStatement} onValueChange={setOpeningStatement} />
        {invalidOpening && <FieldError match>Use at least 20 characters.</FieldError>}
      </Field>
      <Field name="generatedSummary">
        <FieldLabel>Generated summary</FieldLabel>
        <Textarea readOnly defaultValue="Generated from the published workflow configuration." />
      </Field>
      <Field name="lockedInstructions" disabled>
        <FieldLabel>Instructions</FieldLabel>
        <Textarea defaultValue="Instructions are managed by the workspace owner." />
      </Field>
    </div>
  )
}
