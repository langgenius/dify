import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldDescription, FieldError } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import {
  TimePicker,
  TimePickerClear,
  TimePickerContent,
  TimePickerLabel,
  TimePickerTrigger,
} from '@langgenius/dify-ui/time-picker'
import * as React from 'react'

export function TimePickerFormDemo() {
  const [runAt, setRunAt] = React.useState<string | null>('08:30')
  const [submitted, setSubmitted] = React.useState('')

  return (
    <Form
      aria-label="Workflow schedule"
      className="flex w-full max-w-72 flex-col gap-4"
      onFormSubmit={(values) => setSubmitted(JSON.stringify(values))}
    >
      <Field name="runAt">
        <TimePicker
          required
          value={runAt}
          onValueChange={(value) => {
            setRunAt(value)
            setSubmitted('')
          }}
        >
          <TimePickerLabel>Workflow run time</TimePickerLabel>
          <div className="flex items-center gap-1">
            <TimePickerTrigger className="w-auto min-w-0 flex-1" />
            <div className="size-8 shrink-0">
              <TimePickerClear aria-label="Clear workflow run time" />
            </div>
          </div>
          <TimePickerContent />
        </TimePicker>
        <FieldDescription>The workflow runs every day at this time.</FieldDescription>
        <FieldError match="valueMissing">Choose a run time.</FieldError>
      </Field>
      <div className="flex gap-2">
        <Button type="submit" variant="primary">
          Save schedule
        </Button>
      </div>
      <p aria-live="polite" className="system-xs-regular break-all text-text-tertiary tabular-nums">
        Value: {runAt ?? 'null'}
        {submitted && ` · Submitted: ${submitted}`}
      </p>
    </Form>
  )
}
