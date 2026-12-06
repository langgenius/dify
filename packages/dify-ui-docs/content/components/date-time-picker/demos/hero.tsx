import {
  DateTimePicker,
  DateTimePickerClear,
  DateTimePickerContent,
  DateTimePickerGroup,
  DateTimePickerLabel,
  DateTimePickerTrigger,
} from '@langgenius/dify-ui/date-time-picker'

const defaultPublishAt = new Date('2026-12-15T09:30:00Z')

export function DateTimePickerHeroDemo() {
  return (
    <DateTimePicker timeZone="UTC" defaultValue={defaultPublishAt}>
      <div className="flex w-full max-w-72 flex-col gap-1">
        <DateTimePickerLabel>Publish app at (UTC)</DateTimePickerLabel>
        <DateTimePickerGroup className="w-full">
          <DateTimePickerTrigger />
          <DateTimePickerClear aria-label="Clear publish time" />
        </DateTimePickerGroup>
      </div>
      <DateTimePickerContent />
    </DateTimePicker>
  )
}
