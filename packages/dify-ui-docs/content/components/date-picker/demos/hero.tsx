import {
  DatePicker,
  DatePickerClear,
  DatePickerContent,
  DatePickerLabel,
  DatePickerTrigger,
} from '@langgenius/dify-ui/date-picker'

export function DatePickerHeroDemo() {
  return (
    <DatePicker defaultValue="2026-11-18">
      <div className="flex flex-col gap-1">
        <DatePickerLabel>Logs since</DatePickerLabel>
        <div className="flex items-center gap-1">
          <DatePickerTrigger className="w-48" />
          <DatePickerClear aria-label="Clear logs since" />
        </div>
      </div>
      <DatePickerContent />
    </DatePicker>
  )
}
