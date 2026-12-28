'use client'

import type { NonNullableVariantProps } from '../internal/variant-props'
import { Meter as BaseMeter } from '@base-ui/react/meter'
import { cva } from 'class-variance-authority'
import { cn } from '../cn'
import { resolveClassName } from '../internal/resolve-class-name'

/**
 * Displays a numeric value within a known range, such as quota usage, capacity, or a score.
 * Renders a `<div>` element.
 *
 * Use `Progress` instead for task completion; `role="meter"` and `role="progressbar"` are not
 * interchangeable.
 *
 * Upstream: [Base UI Meter](https://base-ui.com/react/components/meter)
 */
const Meter = BaseMeter.Root
type MeterProps = BaseMeter.Root.Props

// Same bar as ProgressTrack; change both together.
const meterTrackClassName =
  'relative block h-1 w-full overflow-hidden rounded-md bg-components-progress-bar-bg'

type MeterTrackProps = BaseMeter.Track.Props

function MeterTrack({ className, ...props }: MeterTrackProps) {
  return (
    <BaseMeter.Track
      className={(state) => cn(meterTrackClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}

// Same bar as ProgressIndicator; change both together.
const meterIndicatorVariants = cva(
  'block h-full rounded-md transition-[width] motion-reduce:transition-none',
  {
    variants: {
      tone: {
        neutral: 'bg-components-progress-bar-progress-solid',
        warning: 'bg-components-progress-warning-progress',
        error: 'bg-components-progress-error-progress',
      },
    },
    defaultVariants: {
      tone: 'neutral',
    },
  },
)

type MeterTone = NonNullable<NonNullableVariantProps<typeof meterIndicatorVariants>['tone']>

type MeterIndicatorProps = BaseMeter.Indicator.Props & {
  /**
   * The color of the indicator, conveying how critical the measured value is.
   * @default 'neutral'
   */
  tone?: MeterTone
}

function MeterIndicator({ className, tone, ...props }: MeterIndicatorProps) {
  return (
    <BaseMeter.Indicator
      className={(state) =>
        cn(meterIndicatorVariants({ tone }), resolveClassName(className, state))
      }
      {...props}
    />
  )
}

const meterValueClassName = 'system-xs-regular text-text-tertiary tabular-nums'
type MeterValueProps = BaseMeter.Value.Props

function MeterValue({ className, ...props }: MeterValueProps) {
  return (
    <BaseMeter.Value
      className={(state) => cn(meterValueClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}

const meterLabelClassName = 'system-xs-medium text-text-tertiary'
type MeterLabelProps = BaseMeter.Label.Props

function MeterLabel({ className, ...props }: MeterLabelProps) {
  return (
    <BaseMeter.Label
      className={(state) => cn(meterLabelClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}

export { Meter, MeterIndicator, MeterLabel, MeterTrack, MeterValue }
export type {
  MeterIndicatorProps,
  MeterLabelProps,
  MeterProps,
  MeterTone,
  MeterTrackProps,
  MeterValueProps,
}
