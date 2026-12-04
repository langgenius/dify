'use client'

import type { ProgressCircleProps } from './progress-circle'
import { Progress as BaseProgress } from '@base-ui/react/progress'
import { cn } from '../cn'
import { resolveClassName } from '../internal/resolve-class-name'
import { ProgressCircle } from './progress-circle'

/**
 * Groups all parts of a linear progress bar and exposes task completion status to assistive
 * technology.
 * Renders a `<div>` element.
 *
 * Use `Meter` instead for a numeric value within a known range rather than task completion.
 *
 * Upstream: [Base UI Progress](https://base-ui.com/react/components/progress)
 */
const Progress = BaseProgress.Root
type ProgressProps = BaseProgress.Root.Props

type ProgressTrackProps = BaseProgress.Track.Props

// Same bar as MeterTrack; change both together.
function ProgressTrack({ className, ...props }: ProgressTrackProps) {
  return (
    <BaseProgress.Track
      className={(state) =>
        cn(
          'relative block h-1 w-full overflow-hidden rounded-md bg-components-progress-bar-bg',
          resolveClassName(className, state),
        )
      }
      {...props}
    />
  )
}

type ProgressIndicatorProps = BaseProgress.Indicator.Props

// Same bar as MeterIndicator; change both together.
function ProgressIndicator({ className, ...props }: ProgressIndicatorProps) {
  return (
    <BaseProgress.Indicator
      className={(state) =>
        cn(
          'block h-full rounded-md bg-components-progress-bar-progress-solid transition-[width] data-indeterminate:hidden motion-reduce:transition-none',
          resolveClassName(className, state),
        )
      }
      {...props}
    />
  )
}

type ProgressLabelProps = BaseProgress.Label.Props

function ProgressLabel({ className, ...props }: ProgressLabelProps) {
  return (
    <BaseProgress.Label
      className={(state) =>
        cn('system-xs-medium text-text-tertiary', resolveClassName(className, state))
      }
      {...props}
    />
  )
}

type ProgressValueProps = BaseProgress.Value.Props

function ProgressValue({ className, ...props }: ProgressValueProps) {
  return (
    <BaseProgress.Value
      className={(state) =>
        cn('system-xs-regular text-text-tertiary tabular-nums', resolveClassName(className, state))
      }
      {...props}
    />
  )
}

export { Progress, ProgressCircle, ProgressIndicator, ProgressLabel, ProgressTrack, ProgressValue }
export type {
  ProgressCircleProps,
  ProgressIndicatorProps,
  ProgressLabelProps,
  ProgressProps,
  ProgressTrackProps,
  ProgressValueProps,
}
