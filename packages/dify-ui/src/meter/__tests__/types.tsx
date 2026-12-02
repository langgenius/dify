import type {
  MeterIndicatorProps,
  MeterLabelProps,
  MeterProps,
  MeterTone,
  MeterTrackProps,
  MeterValueProps,
} from '@langgenius/dify-ui/meter'
import type * as React from 'react'
import {
  Meter,
  MeterIndicator,
  MeterLabel,
  MeterTrack,
  MeterValue,
} from '@langgenius/dify-ui/meter'
import { expectTypeOf } from 'vite-plus/test'

export function meterTypeContracts(
  divRef: React.Ref<HTMLDivElement>,
  spanRef: React.Ref<HTMLSpanElement>,
) {
  expectTypeOf<MeterProps['value']>().toEqualTypeOf<number>()
  expectTypeOf<MeterTone>().toEqualTypeOf<'neutral' | 'warning' | 'error'>()
  expectTypeOf<MeterIndicatorProps['tone']>().toEqualTypeOf<MeterTone | undefined>()
  expectTypeOf<MeterValueProps['children']>().toEqualTypeOf<
    null | ((formattedValue: string, value: number) => React.ReactNode) | undefined
  >()

  const checkParts = (track: MeterTrackProps, label: MeterLabelProps) => ({ label, track })

  const meter = (
    <Meter
      ref={divRef}
      value={0.73}
      min={0}
      max={1}
      format={{ style: 'percent', maximumFractionDigits: 0 }}
      locale="en-US"
      aria-label="Storage quota"
      getAriaValueText={(formattedValue, value) => {
        expectTypeOf(formattedValue).toEqualTypeOf<string>()
        expectTypeOf(value).toEqualTypeOf<number>()
        return `${formattedValue} (${value})`
      }}
      className={(state) => (Object.keys(state).length > 0 ? 'w-full' : 'w-full')}
      style={() => ({ width: '100%' })}
    >
      <MeterLabel ref={spanRef} className={() => 'font-medium'}>
        Storage
      </MeterLabel>
      <MeterTrack ref={divRef} className={() => 'h-1'}>
        <MeterIndicator ref={divRef} tone="warning" className={() => 'rounded-md'} />
      </MeterTrack>
      <MeterValue ref={spanRef}>
        {(formattedValue, value) => {
          expectTypeOf(formattedValue).toEqualTypeOf<string>()
          expectTypeOf(value).toEqualTypeOf<number>()
          return formattedValue
        }}
      </MeterValue>
    </Meter>
  )

  const tonesAndValues = [
    <Meter key="neutral" value={40} aria-label="Neutral quota">
      <MeterTrack>
        <MeterIndicator tone="neutral" />
      </MeterTrack>
      <MeterValue />
    </Meter>,
    <Meter key="error" value={95} aria-label="Error quota">
      <MeterTrack>
        <MeterIndicator tone="error" />
      </MeterTrack>
      <MeterValue>{null}</MeterValue>
    </Meter>,
  ]

  // @ts-expect-error Meter requires a numeric value prop.
  const missingValue = <Meter aria-label="Quota" />

  // @ts-expect-error Meter value must be a finite number and does not accept null.
  const nullValue = <Meter value={null} aria-label="Quota" />

  // @ts-expect-error Meter value must be a number, not a string.
  const stringValue = <Meter value="42" aria-label="Quota" />

  // @ts-expect-error MeterIndicator tone does not accept null.
  const nullTone = <MeterIndicator tone={null} />

  // @ts-expect-error Only neutral, warning, and error tones are allowed.
  const invalidTone = <MeterIndicator tone="success" />

  // @ts-expect-error MeterValue children only accepts a render function or null.
  const staticValueChildren = <MeterValue>42%</MeterValue>

  return {
    checkParts,
    invalidTone,
    meter,
    missingValue,
    nullTone,
    nullValue,
    staticValueChildren,
    stringValue,
    tonesAndValues,
  }
}
