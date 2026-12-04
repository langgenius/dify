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
      <div className="flex w-full max-w-60 flex-col gap-1">
        <DatePickerLabel>Logs since</DatePickerLabel>
        <div className="flex items-center gap-1">
          <DatePickerTrigger className="w-auto min-w-0 flex-1" />
          <div className="size-8 shrink-0">
            <DatePickerClear aria-label="Clear logs since" />
          </div>
        </div>
      </div>
      <DatePickerContent />
    </DatePicker>
  )
}
