import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import {
  NumberField,
  NumberFieldControls,
  NumberFieldDecrement,
  NumberFieldGroup,
  NumberFieldIncrement,
  NumberFieldInput,
} from '@langgenius/dify-ui/number-field'
import * as React from 'react'

type RetrievalSettingsValues = {
  chunkSize: number
}

export function NumberFieldValidationDemo() {
  const [savedChunkSize, setSavedChunkSize] = React.useState<number | null>(null)

  return (
    <Form<RetrievalSettingsValues>
      aria-label="Retrieval settings"
      className="grid w-full max-w-80 gap-4"
      onChange={() => {
        if (savedChunkSize !== null) setSavedChunkSize(null)
      }}
      onFormSubmit={(values) => setSavedChunkSize(values.chunkSize)}
    >
      <Field name="chunkSize">
        <FieldLabel>Maximum chunk length</FieldLabel>
        <NumberField
          required
          min={100}
          max={4000}
          smallStep={1}
          onValueChange={() => {
            if (savedChunkSize !== null) setSavedChunkSize(null)
          }}
        >
          <NumberFieldGroup>
            <NumberFieldInput placeholder="e.g. 1024" />
            <NumberFieldControls>
              <NumberFieldIncrement />
              <NumberFieldDecrement />
            </NumberFieldControls>
          </NumberFieldGroup>
        </NumberField>
        <FieldDescription>Characters per chunk, from 100 to 4000.</FieldDescription>
        <FieldError match="valueMissing">Maximum chunk length is required.</FieldError>
      </Field>
      <div className="flex items-center justify-between gap-3">
        <span
          role="status"
          className="min-w-0 truncate system-xs-regular text-text-success tabular-nums"
        >
          {savedChunkSize !== null ? `Saved (${savedChunkSize} characters)` : ''}
        </span>
        <Button type="submit" variant="primary" className="shrink-0">
          Save
        </Button>
      </div>
    </Form>
  )
}
