import {
  TimePicker,
  TimePickerClear,
  TimePickerContent,
  TimePickerGroup,
  TimePickerLabel,
  TimePickerTrigger,
} from '@langgenius/dify-ui/time-picker'

export function TimePickerHeroDemo() {
  return (
    <TimePicker defaultValue="09:00">
      <div className="flex w-full max-w-52 flex-col gap-1">
        <TimePickerLabel>Daily digest time</TimePickerLabel>
        <TimePickerGroup className="w-full">
          <TimePickerTrigger />
          <TimePickerClear aria-label="Clear daily digest time" />
        </TimePickerGroup>
      </div>
      <TimePickerContent />
    </TimePicker>
  )
}
