import {
  DatePicker,
  DatePickerClear,
  DatePickerContent,
  DatePickerGroup,
  DatePickerLabel,
  DatePickerTrigger,
} from '@langgenius/dify-ui/date-picker'

export function DatePickerHeroDemo() {
  return (
    <DatePicker defaultValue="2026-11-18">
      <div className="flex w-full max-w-60 flex-col gap-1">
        <DatePickerLabel>Logs since</DatePickerLabel>
        <DatePickerGroup className="w-full">
          <DatePickerTrigger />
          <DatePickerClear aria-label="Clear logs since" />
        </DatePickerGroup>
      </div>
      <DatePickerContent />
    </DatePicker>
  )
}
