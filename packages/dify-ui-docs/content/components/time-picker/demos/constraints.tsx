import {
  TimePicker,
  TimePickerContent,
  TimePickerLabel,
  TimePickerTrigger,
} from '@langgenius/dify-ui/time-picker'
import * as React from 'react'

function isBusinessHours(time: string) {
  return time >= '09:00' && time < '18:00'
}

export function TimePickerConstraintsDemo() {
  const hintId = React.useId()

  return (
    <TimePicker defaultValue="20:00" minuteStep={30} isTimeUnavailable={isBusinessHours}>
      <div className="flex w-full max-w-60 flex-col gap-1">
        <TimePickerLabel>Reindex window starts at</TimePickerLabel>
        <TimePickerTrigger className="w-full" aria-describedby={hintId} />
        <p id={hintId} className="system-xs-regular text-text-tertiary">
          30-minute steps; 9:00 AM–5:59 PM is unavailable.
        </p>
      </div>
      <TimePickerContent />
    </TimePicker>
  )
}
