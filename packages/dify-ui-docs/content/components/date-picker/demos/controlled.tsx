import type { DatePickerChangeEventReason } from '@langgenius/dify-ui/date-picker'
import {
  DatePicker,
  DatePickerClear,
  DatePickerContent,
  DatePickerLabel,
  DatePickerTrigger,
} from '@langgenius/dify-ui/date-picker'
import * as React from 'react'

export function DatePickerControlledDemo() {
  const [expiresOn, setExpiresOn] = React.useState<string | null>('2027-03-31')
  const [reason, setReason] = React.useState<DatePickerChangeEventReason | null>(null)

  return (
    <div className="flex flex-col items-start gap-2">
      <DatePicker
        value={expiresOn}
        onValueChange={(value, details) => {
          setExpiresOn(value)
          setReason(details.reason)
        }}
      >
        <div className="flex flex-col gap-1">
          <DatePickerLabel>API key expires on</DatePickerLabel>
          <div className="flex items-center gap-1">
            <DatePickerTrigger className="w-48" />
            <DatePickerClear aria-label="Clear expiry date" />
          </div>
        </div>
        <DatePickerContent />
      </DatePicker>
      <p className="system-xs-regular text-text-tertiary">
        Value: {expiresOn ?? 'null'}
        {reason && ` · Last change: ${reason}`}
      </p>
    </div>
  )
}
