import {
  DateTimePicker,
  DateTimePickerContent,
  DateTimePickerLabel,
  DateTimePickerTrigger,
  DateTimePickerValue,
} from '@langgenius/dify-ui/date-time-picker'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import * as React from 'react'

const timeZones = [
  { label: 'UTC', value: 'UTC' },
  { label: 'New York', value: 'America/New_York' },
  { label: 'Berlin', value: 'Europe/Berlin' },
  { label: 'Tokyo', value: 'Asia/Tokyo' },
]

export function DateTimePickerTimeZoneDemo() {
  const [timeZone, setTimeZone] = React.useState('America/New_York')
  const [expiresAt, setExpiresAt] = React.useState<Date | null>(
    () => new Date('2026-12-20T23:00:00Z'),
  )
  const zoneLabel = timeZones.find((zone) => zone.value === timeZone)?.label

  return (
    <div className="flex flex-col items-start gap-4">
      <Select
        items={timeZones}
        value={timeZone}
        onValueChange={(value) => {
          if (value) setTimeZone(value)
        }}
      >
        <div className="flex flex-col gap-1">
          <SelectLabel>Workspace time zone</SelectLabel>
          <SelectTrigger className="w-72">
            <SelectValue />
          </SelectTrigger>
        </div>
        <SelectContent>
          {timeZones.map((zone) => (
            <SelectItem key={zone.value} value={zone.value}>
              <SelectItemText>{zone.label}</SelectItemText>
              <SelectItemIndicator />
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <DateTimePicker timeZone={timeZone} value={expiresAt} onValueChange={setExpiresAt}>
        <div className="flex flex-col gap-1">
          <DateTimePickerLabel>Share link expires at</DateTimePickerLabel>
          <DateTimePickerTrigger className="w-72">
            <DateTimePickerValue>
              {(value) => (
                <React.Fragment>
                  {value} <span className="text-text-tertiary">{zoneLabel}</span>
                </React.Fragment>
              )}
            </DateTimePickerValue>
          </DateTimePickerTrigger>
        </div>
        <DateTimePickerContent />
      </DateTimePicker>
      <p className="system-xs-regular text-text-tertiary">
        Stored instant: {expiresAt?.toISOString() ?? 'null'}
      </p>
    </div>
  )
}
