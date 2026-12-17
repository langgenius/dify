import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { Textarea } from '@langgenius/dify-ui/textarea'
import * as React from 'react'

type KnowledgeBaseValues = {
  description: string
}

export function TextareaValidationDemo() {
  const [saved, setSaved] = React.useState(false)

  return (
    <Form<KnowledgeBaseValues>
      aria-label="Knowledge base settings"
      className="grid w-full max-w-80 gap-4"
      onChange={() => {
        if (saved) setSaved(false)
      }}
      onFormSubmit={() => setSaved(true)}
    >
      <Field name="description">
        <FieldLabel>Description</FieldLabel>
        <Textarea
          required
          minLength={20}
          placeholder="e.g. Product FAQs and troubleshooting guides for the support team."
        />
        <FieldDescription>Shown to teammates when they choose a knowledge source.</FieldDescription>
        <FieldError match="valueMissing">Description is required.</FieldError>
        <FieldError match="tooShort">Use at least 20 characters.</FieldError>
      </Field>
      <div className="flex items-center justify-between gap-3">
        <span role="status" className="min-w-0 truncate system-xs-regular text-text-success">
          {saved ? 'Description saved' : ''}
        </span>
        <Button type="submit" variant="primary" className="shrink-0">
          Save
        </Button>
      </div>
    </Form>
  )
}
