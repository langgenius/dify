import {
  DatePicker,
  DatePickerContent,
  DatePickerLabel,
  DatePickerTrigger,
} from '@langgenius/dify-ui/date-picker'

function isWeekend(date: string) {
  const year = Number(date.slice(0, 4))
  const monthIndex = Number(date.slice(5, 7)) - 1
  const day = Number(date.slice(8, 10))
  const weekday = new Date(Date.UTC(year, monthIndex, day)).getUTCDay()
  return weekday === 0 || weekday === 6
}

export function DatePickerConstraintsDemo() {
  return (
    <DatePicker
      defaultValue="2026-12-07"
      minDate="2026-12-01"
      maxDate="2027-01-31"
      isDateUnavailable={isWeekend}
    >
      <div className="flex flex-col gap-1">
        <DatePickerLabel>Maintenance date</DatePickerLabel>
        <DatePickerTrigger className="w-48" />
      </div>
      <DatePickerContent />
    </DatePicker>
  )
}
