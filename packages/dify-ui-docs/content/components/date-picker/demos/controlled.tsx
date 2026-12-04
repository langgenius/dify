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
    <div className="flex w-full max-w-64 flex-col gap-2">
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
            <DatePickerTrigger className="w-auto min-w-0 flex-1" />
            <div className="size-8 shrink-0">
              <DatePickerClear aria-label="Clear expiry date" />
            </div>
          </div>
        </div>
        <DatePickerContent />
      </DatePicker>
      <p aria-live="polite" className="system-xs-regular text-text-tertiary tabular-nums">
        Value: {expiresOn ?? 'null'}
        {reason && ` · Last change: ${reason}`}
      </p>
    </div>
  )
}
