import type { MeterTone } from '@langgenius/dify-ui/meter'
import {
  Meter,
  MeterIndicator,
  MeterLabel,
  MeterTrack,
  MeterValue,
} from '@langgenius/dify-ui/meter'

const quotas = [
  { label: 'Apps', used: 4, limit: 10 },
  { label: 'Documents', used: 43, limit: 50 },
  { label: 'Team members', used: 5, limit: 5 },
]

function toneFor(used: number, limit: number): MeterTone {
  if (used >= limit) return 'error'
  if (used / limit >= 0.8) return 'warning'
  return 'neutral'
}

export function MeterTonesDemo() {
  return (
    <div className="flex w-full max-w-80 flex-col gap-4">
      {quotas.map((quota) => (
        <Meter
          key={quota.label}
          value={quota.used}
          max={quota.limit}
          locale="en-US"
          format={{ maximumFractionDigits: 0 }}
          getAriaValueText={(formattedValue) => `${formattedValue} of ${quota.limit}`}
          className="flex flex-col gap-2"
        >
          <div className="flex items-center justify-between gap-2">
            <MeterLabel className="truncate">{quota.label}</MeterLabel>
            <MeterValue className="shrink-0">
              {(formattedValue) => `${formattedValue} / ${quota.limit}`}
            </MeterValue>
          </div>
          <MeterTrack>
            <MeterIndicator tone={toneFor(quota.used, quota.limit)} />
          </MeterTrack>
        </Meter>
      ))}
    </div>
  )
}
