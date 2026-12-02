'use client'

import type { VariantProps } from 'class-variance-authority'
import { Progress as BaseProgress } from '@base-ui/react/progress'
import { cva } from 'class-variance-authority'
import { cn } from '../cn'
import { resolveClassName } from '../internal/resolve-class-name'

const progressCircleRootVariants = cva('inline-flex shrink-0 items-center justify-center', {
  variants: {
    size: {
      small: 'size-3',
      medium: 'size-4',
      large: 'size-5',
    },
  },
  defaultVariants: {
    size: 'small',
  },
})

const progressCircleColorClasses = {
  gray: {
    stroke: 'stroke-components-progress-gray-border',
    fill: 'fill-components-progress-gray-bg',
    sector: 'fill-components-progress-gray-progress',
  },
  white: {
    stroke: 'stroke-components-progress-white-border',
    fill: 'fill-components-progress-white-bg',
    sector: 'fill-components-progress-white-progress',
  },
  blue: {
    stroke: 'stroke-components-progress-brand-border',
    fill: 'fill-components-progress-brand-bg',
    sector: 'fill-components-progress-brand-progress',
  },
  warning: {
    stroke: 'stroke-components-progress-warning-border',
    fill: 'fill-components-progress-warning-bg',
    sector: 'fill-components-progress-warning-progress',
  },
  error: {
    stroke: 'stroke-components-progress-error-border',
    fill: 'fill-components-progress-error-bg',
    sector: 'fill-components-progress-error-progress',
  },
} as const

type ProgressCircleSize = NonNullable<VariantProps<typeof progressCircleRootVariants>['size']>
type ProgressCircleColor = keyof typeof progressCircleColorClasses

const progressCircleSizeValues = {
  small: 12,
  medium: 16,
  large: 20,
} as const satisfies Record<ProgressCircleSize, number>

type ProgressCircleAccessibleNameProps =
  | {
      'aria-label': string
      'aria-labelledby'?: never
    }
  | {
      'aria-label'?: never
      'aria-labelledby': string
    }

type ProgressCircleProps = Omit<
  BaseProgress.Root.Props,
  'children' | 'aria-label' | 'aria-labelledby'
> &
  ProgressCircleAccessibleNameProps & {
    color?: ProgressCircleColor
    size?: ProgressCircleSize
    circleStrokeWidth?: number
  }

function getProgressPercentage(value: number | null, min: number, max: number) {
  if (value === null || !Number.isFinite(value) || max <= min) return null

  return Math.min(100, Math.max(0, ((value - min) / (max - min)) * 100))
}

function getSectorPath(size: number, percentage: number | null) {
  if (percentage === null || percentage <= 0) return ''

  const radius = size / 2
  const center = size / 2

  if (percentage >= 100) {
    return `
      M ${center},${center - radius}
      A ${radius},${radius} 0 1 1 ${center},${center + radius}
      A ${radius},${radius} 0 1 1 ${center},${center - radius}
      Z
    `
  }

  const angle = (percentage / 100) * 360
  const radians = (angle * Math.PI) / 180
  const x = center + radius * Math.cos(radians - Math.PI / 2)
  const y = center + radius * Math.sin(radians - Math.PI / 2)
  const largeArcFlag = percentage > 50 ? 1 : 0

  return `
    M ${center},${center}
    L ${center},${center - radius}
    A ${radius},${radius} 0 ${largeArcFlag} 1 ${x},${y}
    Z
  `
}

function ProgressCircle({
  className,
  color = 'blue',
  size = 'small',
  circleStrokeWidth = 1,
  value,
  min = 0,
  max = 100,
  ...props
}: ProgressCircleProps) {
  const numericSize = progressCircleSizeValues[size]
  const percentage = getProgressPercentage(value, min, max)
  const radius = numericSize / 2
  const center = numericSize / 2
  const pathData = getSectorPath(numericSize, percentage)
  const colors = progressCircleColorClasses[color]

  return (
    <BaseProgress.Root
      className={(state) =>
        cn(progressCircleRootVariants({ size }), resolveClassName(className, state))
      }
      value={value}
      min={min}
      max={max}
      {...props}
    >
      <svg
        width={numericSize + circleStrokeWidth}
        height={numericSize + circleStrokeWidth}
        viewBox={`0 0 ${numericSize + circleStrokeWidth} ${numericSize + circleStrokeWidth}`}
        aria-hidden="true"
        className="block"
      >
        <circle
          className={cn(colors.fill, colors.stroke)}
          cx={center + circleStrokeWidth / 2}
          cy={center + circleStrokeWidth / 2}
          r={radius}
          strokeWidth={circleStrokeWidth}
        />
        {pathData && (
          <path
            className={colors.sector}
            d={pathData}
            transform={`translate(${circleStrokeWidth / 2}, ${circleStrokeWidth / 2})`}
          />
        )}
      </svg>
    </BaseProgress.Root>
  )
}

const Progress = BaseProgress.Root
type ProgressProps = BaseProgress.Root.Props

const progressTrackClassName =
  'relative block h-2 w-full overflow-hidden rounded-full bg-divider-deep'

type ProgressTrackProps = BaseProgress.Track.Props

function ProgressTrack({ className, ...props }: ProgressTrackProps) {
  return (
    <BaseProgress.Track
      className={(state) => cn(progressTrackClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}

const progressIndicatorVariants = cva(
  'block h-full rounded-full transition-[width] data-indeterminate:w-full motion-safe:data-indeterminate:animate-pulse motion-reduce:transition-none',
  {
    variants: {
      tone: {
        brand:
          'bg-components-button-primary-bg data-indeterminate:bg-components-button-primary-bg/30',
        neutral:
          'bg-components-progress-bar-progress-solid data-indeterminate:bg-components-progress-bar-progress-solid/30',
        warning:
          'bg-components-progress-warning-progress data-indeterminate:bg-components-progress-warning-progress/30',
        error:
          'bg-components-progress-error-progress data-indeterminate:bg-components-progress-error-progress/30',
      },
    },
    defaultVariants: {
      tone: 'brand',
    },
  },
)

type ProgressTone = NonNullable<VariantProps<typeof progressIndicatorVariants>['tone']>

type ProgressIndicatorProps = BaseProgress.Indicator.Props & {
  tone?: ProgressTone
}

function ProgressIndicator({ className, tone, ...props }: ProgressIndicatorProps) {
  return (
    <BaseProgress.Indicator
      className={(state) =>
        cn(progressIndicatorVariants({ tone }), resolveClassName(className, state))
      }
      {...props}
    />
  )
}

const progressLabelClassName = 'system-sm-medium text-text-primary'
type ProgressLabelProps = BaseProgress.Label.Props

function ProgressLabel({ className, ...props }: ProgressLabelProps) {
  return (
    <BaseProgress.Label
      className={(state) => cn(progressLabelClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}

const progressValueClassName = 'system-sm-medium text-text-secondary tabular-nums'
type ProgressValueProps = BaseProgress.Value.Props

function ProgressValue({ className, ...props }: ProgressValueProps) {
  return (
    <BaseProgress.Value
      className={(state) => cn(progressValueClassName, resolveClassName(className, state))}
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
  ProgressTone,
  ProgressTrackProps,
  ProgressValueProps,
}
