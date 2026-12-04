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
      <div className="flex w-full max-w-52 flex-col gap-1">
        <TimePickerLabel>Daily digest time</TimePickerLabel>
        <div className="flex items-center gap-1">
          <TimePickerTrigger className="w-auto min-w-0 flex-1" />
          <div className="size-8 shrink-0">
            <TimePickerClear aria-label="Clear daily digest time" />
          </div>
        </div>
      </div>
      <TimePickerContent />
    </TimePicker>
  )
}
