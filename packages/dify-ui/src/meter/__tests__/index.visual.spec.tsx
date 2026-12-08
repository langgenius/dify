import { Meter, MeterIndicator, MeterLabel, MeterTrack, MeterValue } from '..'
import { describeVisual } from '../../../test-utils/visual-test'

const METER_CASES = [
  { label: 'Storage (neutral)', tone: 'neutral', value: 35 },
  { label: 'Tokens (warning)', tone: 'warning', value: 78 },
  { label: 'Quota (error)', tone: 'error', value: 96 },
] as const

describeVisual('meter', {
  tones: {
    width: 400,
    render: () => (
      <div className="flex flex-col gap-4">
        {METER_CASES.map(({ label, tone, value }) => (
          <Meter key={label} value={value} className="flex flex-col gap-1.5">
            <div className="flex items-center justify-between">
              <MeterLabel>{label}</MeterLabel>
              <MeterValue />
            </div>
            <MeterTrack>
              <MeterIndicator tone={tone} />
            </MeterTrack>
          </Meter>
        ))}

        <Meter
          value={0.64}
          min={0}
          max={1}
          format={{ style: 'percent', maximumFractionDigits: 0 }}
          className="flex flex-col gap-1.5"
        >
          <div className="flex items-center justify-between">
            <MeterLabel>Retrieval score (percent)</MeterLabel>
            <MeterValue />
          </div>
          <MeterTrack>
            <MeterIndicator tone="neutral" />
          </MeterTrack>
        </Meter>
      </div>
    ),
  },
})
