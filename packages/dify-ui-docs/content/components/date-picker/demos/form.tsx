import { Button } from '@langgenius/dify-ui/button'
import {
  DatePicker,
  DatePickerContent,
  DatePickerLabel,
  DatePickerTrigger,
} from '@langgenius/dify-ui/date-picker'
import { Field, FieldDescription, FieldError } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import * as React from 'react'

export function DatePickerFormDemo() {
  const [submitted, setSubmitted] = React.useState('')

  return (
    <Form
      aria-label="Export usage report"
      className="flex w-full max-w-72 flex-col gap-4"
      onFormSubmit={(values) => setSubmitted(JSON.stringify(values))}
      onReset={() => setSubmitted('')}
    >
      <Field name="reportDate">
        <DatePicker required>
          <DatePickerLabel>Usage report date</DatePickerLabel>
          <DatePickerTrigger className="w-full" />
          <DatePickerContent />
        </DatePicker>
        <FieldDescription>Submitted as YYYY-MM-DD, without a time zone.</FieldDescription>
        <FieldError match="valueMissing">Choose a report date.</FieldError>
      </Field>
      <div className="flex gap-2">
        <Button type="submit" variant="primary">
          Export
        </Button>
        <Button type="reset" variant="secondary">
          Reset
        </Button>
      </div>
      {submitted && (
        <p
          aria-live="polite"
          className="system-xs-regular break-all text-text-tertiary tabular-nums"
        >
          Submitted: {submitted}
        </p>
      )}
    </Form>
  )
}
