import {
  Meter,
  MeterIndicator,
  MeterLabel,
  MeterTrack,
  MeterValue,
} from '@langgenius/dify-ui/meter'

export function MeterHeroDemo() {
  return (
    <Meter
      value={1240}
      max={5000}
      locale="en-US"
      format={{ maximumFractionDigits: 0 }}
      getAriaValueText={(formattedValue) => `${formattedValue} of 5,000 message credits`}
      className="flex w-full max-w-80 flex-col gap-2"
    >
      <div className="flex items-center justify-between gap-2">
        <MeterLabel className="truncate">Message credits</MeterLabel>
        <MeterValue className="shrink-0">
          {(formattedValue) => `${formattedValue} / 5,000`}
        </MeterValue>
      </div>
      <MeterTrack>
        <MeterIndicator />
      </MeterTrack>
    </Meter>
  )
}
