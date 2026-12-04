import {
  TimePicker,
  TimePickerContent,
  TimePickerLabel,
  TimePickerTrigger,
  TimePickerValue,
} from '@langgenius/dify-ui/time-picker'
import * as React from 'react'

export function TimePickerStep24HourDemo() {
  return (
    <TimePicker defaultValue="02:30" hourCycle={24} minuteStep={15} timeZone="UTC">
      <div className="flex w-full max-w-48 flex-col gap-1">
        <TimePickerLabel>Knowledge sync time</TimePickerLabel>
        <TimePickerTrigger className="w-full">
          <TimePickerValue className="min-w-0 truncate">
            {(value) => (
              <React.Fragment>
                {value} <span className="text-text-tertiary">UTC</span>
              </React.Fragment>
            )}
          </TimePickerValue>
          <span aria-hidden="true" className="i-ri-time-line size-4 shrink-0 text-text-tertiary" />
        </TimePickerTrigger>
      </div>
      <TimePickerContent />
    </TimePicker>
  )
}
