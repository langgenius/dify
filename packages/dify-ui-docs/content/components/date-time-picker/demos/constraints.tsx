import {
  DateTimePicker,
  DateTimePickerContent,
  DateTimePickerLabel,
  DateTimePickerTrigger,
} from '@langgenius/dify-ui/date-time-picker'

export function DateTimePickerConstraintsDemo() {
  return (
    <DateTimePicker
      timeZone="Asia/Shanghai"
      hourCycle={24}
      defaultValue={new Date('2026-12-14T14:00:00Z')}
      minDate="2026-12-01"
      maxDate="2026-12-31"
      isTimeUnavailable={({ time }) => time < '08:00' || time >= '23:00'}
    >
      <div className="flex flex-col gap-1">
        <DateTimePickerLabel>Send campaign at (Shanghai)</DateTimePickerLabel>
        <DateTimePickerTrigger className="w-60" />
      </div>
      <DateTimePickerContent />
    </DateTimePicker>
  )
}
