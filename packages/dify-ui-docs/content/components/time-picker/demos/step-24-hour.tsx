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
      <div className="flex flex-col gap-1">
        <TimePickerLabel>Knowledge sync time</TimePickerLabel>
        <TimePickerTrigger className="w-40">
          <TimePickerValue>
            {(value) => (
              <React.Fragment>
                {value} <span className="text-text-tertiary">UTC</span>
              </React.Fragment>
            )}
          </TimePickerValue>
        </TimePickerTrigger>
      </div>
      <TimePickerContent />
    </TimePicker>
  )
}
