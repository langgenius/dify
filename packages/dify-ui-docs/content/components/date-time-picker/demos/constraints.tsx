import {
  DateTimePicker,
  DateTimePickerContent,
  DateTimePickerLabel,
  DateTimePickerTrigger,
} from '@langgenius/dify-ui/date-time-picker'
import * as React from 'react'

const defaultCampaignAt = new Date('2026-12-14T14:00:00Z')

export function DateTimePickerConstraintsDemo() {
  const hintId = React.useId()

  return (
    <DateTimePicker
      timeZone="Asia/Shanghai"
      hourCycle={24}
      defaultValue={defaultCampaignAt}
      minDate="2026-12-01"
      maxDate="2026-12-31"
      isTimeUnavailable={({ time }) => time < '08:00' || time >= '23:00'}
    >
      <div className="flex w-full max-w-64 flex-col gap-1">
        <DateTimePickerLabel>Send campaign at (Shanghai)</DateTimePickerLabel>
        <DateTimePickerTrigger className="w-full" aria-describedby={hintId} />
        <p id={hintId} className="system-xs-regular text-text-tertiary">
          December 2026 only, 08:00–22:59 Shanghai time.
        </p>
      </div>
      <DateTimePickerContent />
    </DateTimePicker>
  )
}
