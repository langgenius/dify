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
      value={0.73}
      max={1}
      format={{ style: 'percent', maximumFractionDigits: 0 }}
      className="flex w-80 flex-col gap-2"
    >
      <div className="flex items-center justify-between">
        <MeterLabel>Relevance score</MeterLabel>
        <MeterValue />
      </div>
      <MeterTrack>
        <MeterIndicator />
      </MeterTrack>
    </Meter>
  )
}
