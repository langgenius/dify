import {
  DateTimePicker,
  DateTimePickerClear,
  DateTimePickerContent,
  DateTimePickerLabel,
  DateTimePickerTrigger,
} from '@langgenius/dify-ui/date-time-picker'

const defaultPublishAt = new Date('2026-12-15T09:30:00Z')

export function DateTimePickerHeroDemo() {
  return (
    <DateTimePicker timeZone="UTC" defaultValue={defaultPublishAt}>
      <div className="flex w-full max-w-72 flex-col gap-1">
        <DateTimePickerLabel>Publish app at (UTC)</DateTimePickerLabel>
        <div className="flex items-center gap-1">
          <DateTimePickerTrigger className="w-auto min-w-0 flex-1" />
          <div className="size-8 shrink-0">
            <DateTimePickerClear aria-label="Clear publish time" />
          </div>
        </div>
      </div>
      <DateTimePickerContent />
    </DateTimePicker>
  )
}
