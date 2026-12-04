import {
  Meter,
  MeterIndicator,
  MeterLabel,
  MeterTrack,
  MeterValue,
} from '@langgenius/dify-ui/meter'

export function MeterFormatDemo() {
  return (
    <Meter
      value={4.2}
      max={5}
      locale="en-US"
      format={{ style: 'unit', unit: 'gigabyte', maximumFractionDigits: 1 }}
      getAriaValueText={(formattedValue) => `${formattedValue} of 5 GB`}
      className="flex w-full max-w-80 flex-col gap-2"
    >
      <div className="flex items-center justify-between gap-2">
        <MeterLabel className="truncate">Vector storage (5 GB)</MeterLabel>
        <MeterValue className="shrink-0" />
      </div>
      <MeterTrack>
        <MeterIndicator />
      </MeterTrack>
    </Meter>
  )
}
