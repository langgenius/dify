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

const defaultExpiresAt = new Date('2026-12-20T23:00:00Z')

export function DateTimePickerTimeZoneDemo() {
  const [timeZone, setTimeZone] = React.useState('America/New_York')
  const [expiresAt, setExpiresAt] = React.useState<Date | null>(defaultExpiresAt)
  const zoneLabel = timeZones.find((zone) => zone.value === timeZone)?.label

  return (
    <div className="flex w-full max-w-72 flex-col gap-4">
      <Select
        items={timeZones}
        value={timeZone}
        onValueChange={(value) => {
          if (value) setTimeZone(value)
        }}
      >
        <div className="flex flex-col gap-1">
          <SelectLabel>Workspace time zone</SelectLabel>
          <SelectTrigger className="w-full">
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
          <DateTimePickerTrigger className="w-full">
            <DateTimePickerValue className="min-w-0 truncate">
              {(value) => (
                <React.Fragment>
                  {value} <span className="text-text-tertiary">{zoneLabel}</span>
                </React.Fragment>
              )}
            </DateTimePickerValue>
            <span
              aria-hidden="true"
              className="i-ri-calendar-line size-4 shrink-0 text-text-tertiary"
            />
          </DateTimePickerTrigger>
        </div>
        <DateTimePickerContent />
      </DateTimePicker>
      <p aria-live="polite" className="system-xs-regular break-all text-text-tertiary tabular-nums">
        Stored instant: {expiresAt?.toISOString() ?? 'null'}
      </p>
    </div>
  )
}
