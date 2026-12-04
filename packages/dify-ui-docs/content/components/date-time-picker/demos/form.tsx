import { Button } from '@langgenius/dify-ui/button'
import {
  DateTimePicker,
  DateTimePickerContent,
  DateTimePickerLabel,
  DateTimePickerTrigger,
} from '@langgenius/dify-ui/date-time-picker'
import * as React from 'react'

export function DateTimePickerFormDemo() {
  const [submitted, setSubmitted] = React.useState('')

  return (
    <form
      aria-label="Schedule batch run"
      className="flex w-full max-w-72 flex-col gap-4"
      onSubmit={(event) => {
        event.preventDefault()
        setSubmitted(JSON.stringify(Object.fromEntries(new FormData(event.currentTarget))))
      }}
      onReset={() => setSubmitted('')}
    >
      <DateTimePicker
        name="startAt"
        timeZone="UTC"
        required
        validationMessage="Choose when the batch run starts."
      >
        <div className="flex flex-col gap-1">
          <DateTimePickerLabel>Batch run starts at (UTC)</DateTimePickerLabel>
          <DateTimePickerTrigger className="w-full" />
        </div>
        <DateTimePickerContent />
      </DateTimePicker>
      <div className="flex gap-2">
        <Button type="submit" variant="primary">
          Schedule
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
    </form>
  )
}
