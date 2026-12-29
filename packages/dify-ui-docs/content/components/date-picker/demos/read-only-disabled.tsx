import {
  DatePicker,
  DatePickerContent,
  DatePickerLabel,
  DatePickerTrigger,
} from '@langgenius/dify-ui/date-picker'
import * as React from 'react'

export function DatePickerReadOnlyDisabledDemo() {
  const readOnlyHintId = React.useId()
  const disabledHintId = React.useId()

  return (
    <div className="grid w-full max-w-lg grid-cols-1 gap-4 sm:grid-cols-2">
      <DatePicker readOnly defaultValue="2026-06-01">
        <div className="flex flex-col gap-1">
          <DatePickerLabel>Plan started on</DatePickerLabel>
          <DatePickerTrigger className="w-full" aria-describedby={readOnlyHintId} />
          <p id={readOnlyHintId} className="system-xs-regular text-text-tertiary">
            Read-only — opens for browsing, cannot be changed.
          </p>
        </div>
        <DatePickerContent />
      </DatePicker>
      <DatePicker disabled defaultValue="2027-01-01">
        <div className="flex flex-col gap-1">
          <DatePickerLabel>Next invoice date</DatePickerLabel>
          <DatePickerTrigger className="w-full" aria-describedby={disabledHintId} />
          <p id={disabledHintId} className="system-xs-regular text-text-tertiary">
            Disabled — skipped by keyboard and form submission.
          </p>
        </div>
        <DatePickerContent />
      </DatePicker>
    </div>
  )
}
