import {
  DateTimePicker,
  DateTimePickerClear,
  DateTimePickerContent,
  DateTimePickerLabel,
  DateTimePickerTrigger,
} from '@langgenius/dify-ui/date-time-picker'

export function DateTimePickerHeroDemo() {
  return (
    <DateTimePicker timeZone="UTC" defaultValue={new Date('2026-12-15T09:30:00Z')}>
      <div className="flex flex-col gap-1">
        <DateTimePickerLabel>Publish app at (UTC)</DateTimePickerLabel>
        <div className="flex items-center gap-1">
          <DateTimePickerTrigger className="w-60" />
          <DateTimePickerClear aria-label="Clear publish time" />
        </div>
      </div>
      <DateTimePickerContent />
    </DateTimePicker>
  )
}
