import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import { Textarea } from '@langgenius/dify-ui/textarea'
import * as React from 'react'

export function TextareaAutoHeightDemo() {
  const [prompt, setPrompt] = React.useState(
    'You are a friendly assistant for Dify Cloud billing questions.',
  )

  return (
    <Field name="systemPrompt" className="w-full max-w-80">
      <FieldLabel>System prompt</FieldLabel>
      <Textarea
        placeholder="You are an assistant for workspace admins…"
        value={prompt}
        onValueChange={setPrompt}
        maxLength={500}
        className="field-sizing-content max-h-40 resize-none"
      />
      <div className="flex items-start justify-between gap-2">
        <FieldDescription>Sent before every conversation. Up to 500 characters.</FieldDescription>
        <span className="shrink-0 py-0.5 body-xs-regular text-text-tertiary tabular-nums">
          {prompt.length}/500
        </span>
      </div>
    </Field>
  )
}
