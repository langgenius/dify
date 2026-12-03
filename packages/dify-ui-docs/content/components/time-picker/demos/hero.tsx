import {
  TimePicker,
  TimePickerClear,
  TimePickerContent,
  TimePickerLabel,
  TimePickerTrigger,
} from '@langgenius/dify-ui/time-picker'

export function TimePickerHeroDemo() {
  return (
    <TimePicker defaultValue="09:00">
      <div className="flex flex-col gap-1">
        <TimePickerLabel>Daily digest time</TimePickerLabel>
        <div className="flex items-center gap-1">
          <TimePickerTrigger className="w-40" />
          <TimePickerClear aria-label="Clear daily digest time" />
        </div>
      </div>
      <TimePickerContent />
    </TimePicker>
  )
}
