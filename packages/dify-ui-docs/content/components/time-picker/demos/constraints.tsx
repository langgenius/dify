import {
  TimePicker,
  TimePickerContent,
  TimePickerLabel,
  TimePickerTrigger,
} from '@langgenius/dify-ui/time-picker'

function isBusinessHours(time: string) {
  return time >= '09:00' && time < '18:00'
}

export function TimePickerConstraintsDemo() {
  return (
    <TimePicker defaultValue="20:00" minuteStep={30} isTimeUnavailable={isBusinessHours}>
      <div className="flex flex-col gap-1">
        <TimePickerLabel>Reindex window starts at</TimePickerLabel>
        <TimePickerTrigger className="w-40" />
      </div>
      <TimePickerContent />
    </TimePicker>
  )
}
