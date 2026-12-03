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
      format={{ maximumFractionDigits: 0 }}
      getAriaValueText={(formattedValue) => `${formattedValue} of 5,000 credits`}
      className="flex w-80 flex-col gap-2"
    >
      <div className="flex items-center justify-between">
        <MeterLabel>Message credits</MeterLabel>
        <MeterValue>{(formattedValue) => `${formattedValue} / 5,000`}</MeterValue>
      </div>
      <MeterTrack>
        <MeterIndicator />
      </MeterTrack>
    </Meter>
  )
}
