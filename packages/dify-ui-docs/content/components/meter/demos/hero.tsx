import {
  Meter,
  MeterIndicator,
  MeterLabel,
  MeterTrack,
  MeterValue,
} from '@langgenius/dify-ui/meter'

export function MeterHeroDemo() {
  return (
    <div className="w-full max-w-96 overflow-hidden rounded-xl border border-divider-subtle bg-components-panel-bg">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-divider-subtle px-4 py-3">
        <div>
          <p className="system-sm-semibold text-text-primary">Workspace usage</p>
          <p className="system-xs-regular text-text-tertiary">Professional plan</p>
        </div>
        <span className="system-xs-regular text-text-tertiary">Resets May 1</span>
      </div>
      <div className="flex flex-col gap-3.5 p-4">
        <Meter
          value={1240}
          max={5000}
          format={{ maximumFractionDigits: 0 }}
          getAriaValueText={(formattedValue) => `${formattedValue} of 5,000 message credits`}
          className="flex flex-col gap-1.5"
        >
          <div className="flex items-center justify-between gap-2">
            <MeterLabel>Message credits</MeterLabel>
            <MeterValue>{(formattedValue) => `${formattedValue} / 5,000`}</MeterValue>
          </div>
          <MeterTrack>
            <MeterIndicator />
          </MeterTrack>
        </Meter>
        <Meter
          value={4.2}
          max={5}
          format={{ maximumFractionDigits: 1 }}
          getAriaValueText={(formattedValue) => `${formattedValue} of 5 GB vector storage`}
          className="flex flex-col gap-1.5"
        >
          <div className="flex items-center justify-between gap-2">
            <MeterLabel>Vector storage</MeterLabel>
            <MeterValue>{(formattedValue) => `${formattedValue} / 5 GB`}</MeterValue>
          </div>
          <MeterTrack>
            <MeterIndicator tone="warning" />
          </MeterTrack>
        </Meter>
      </div>
    </div>
  )
}
