import {
  DatePicker,
  DatePickerContent,
  DatePickerLabel,
  DatePickerTrigger,
} from '@langgenius/dify-ui/date-picker'

export function DatePickerReadOnlyDisabledDemo() {
  return (
    <div className="flex flex-wrap gap-4">
      <DatePicker readOnly defaultValue="2026-06-01">
        <div className="flex flex-col gap-1">
          <DatePickerLabel>Plan started on</DatePickerLabel>
          <DatePickerTrigger className="w-48" />
        </div>
        <DatePickerContent />
      </DatePicker>
      <DatePicker disabled defaultValue="2027-01-01">
        <div className="flex flex-col gap-1">
          <DatePickerLabel>Next invoice date</DatePickerLabel>
          <DatePickerTrigger className="w-48" />
        </div>
        <DatePickerContent />
      </DatePicker>
    </div>
  )
}
