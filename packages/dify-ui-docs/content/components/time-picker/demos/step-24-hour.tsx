import {
  TimePicker,
  TimePickerContent,
  TimePickerLabel,
  TimePickerTrigger,
  TimePickerValue,
} from '@langgenius/dify-ui/time-picker'

export function TimePickerStep24HourDemo() {
  return (
    <TimePicker defaultValue="02:30" hourCycle={24} minuteStep={15} timeZone="UTC">
      <div className="flex flex-col gap-1">
        <TimePickerLabel>Knowledge sync time</TimePickerLabel>
        <TimePickerTrigger className="w-40">
          <TimePickerValue>
            {(value) => (
              <>
                {value} <span className="text-text-tertiary">UTC</span>
              </>
            )}
          </TimePickerValue>
        </TimePickerTrigger>
      </div>
      <TimePickerContent />
    </TimePicker>
  )
}
