'use client'

import type { SkeletonProps } from '../skeleton'
import { Radio as BaseRadio } from '@base-ui/react/radio'
import { RadioGroup as BaseRadioGroup } from '@base-ui/react/radio-group'
import { cn } from '../cn'
import { checkedControlFocusClassName } from '../internal/focus'
import { resolveClassName } from '../internal/resolve-class-name'
import { Skeleton } from '../skeleton'

type RadioGroupProps<Value = string> = BaseRadioGroup.Props<Value>
type RadioGroupChangeEventReason = BaseRadioGroup.ChangeEventReason
type RadioGroupChangeEventDetails = BaseRadioGroup.ChangeEventDetails

/**
 * Provides shared single-selection state and keyboard navigation for a series of radio buttons.
 * Renders a `<div>` element.
 *
 * Upstream: [Base UI Radio Group](https://base-ui.com/react/components/radio-group)
 */
function RadioGroup<Value = string>({ className, ...props }: RadioGroupProps<Value>) {
  return (
    <BaseRadioGroup<Value>
      className={(state) => cn('flex items-center gap-2', resolveClassName(className, state))}
      {...props}
    />
  )
}

type RadioItemProps<Value = string> = BaseRadio.Root.Props<Value>

/**
 * An unstyled radio item for custom radio layouts; pair with `RadioControl` to render the standard
 * indicator.
 * Renders a `<span>` element and a hidden `<input>` beside.
 */
function RadioItem<Value = string>({ className, ...props }: RadioItemProps<Value>) {
  return <BaseRadio.Root<Value> className={className} {...props} />
}

type RadioControlProps = Omit<BaseRadio.Indicator.Props, 'children' | 'keepMounted'>

/**
 * Renders the standard visual radio indicator inside a custom `RadioItem`.
 * Renders a `<span>` element.
 */
function RadioControl({ className, ...props }: RadioControlProps) {
  return (
    <BaseRadio.Indicator
      {...props}
      keepMounted
      className={(state) =>
        cn(
          'inline-flex size-4 shrink-0 touch-manipulation items-center justify-center rounded-full p-0',
          'border border-components-radio-border bg-components-radio-bg shadow-xs shadow-shadow-shadow-3',
          'hover:border-components-radio-border-hover hover:bg-components-radio-bg-hover',
          'data-checked:border-[5px] data-checked:border-components-radio-border-checked data-checked:hover:border-components-radio-border-checked-hover',
          'data-readonly:not-data-disabled:cursor-default data-readonly:not-data-disabled:hover:border-components-radio-border data-readonly:not-data-disabled:hover:bg-components-radio-bg',
          'data-readonly:not-data-disabled:data-checked:hover:border-components-radio-border-checked',
          'data-disabled:cursor-not-allowed data-disabled:border-components-radio-border-disabled data-disabled:bg-components-radio-bg-disabled',
          'data-disabled:hover:border-components-radio-border-disabled data-disabled:hover:bg-components-radio-bg-disabled',
          'data-disabled:data-checked:border-[5px] data-disabled:data-checked:border-components-radio-border-checked-disabled',
          'data-disabled:data-checked:hover:border-components-radio-border-checked-disabled',
          resolveClassName(className, state),
        )
      }
    />
  )
}

type RadioProps<Value = string> = Omit<RadioItemProps<Value>, 'children'>

/**
 * A styled radio button control for standard form rows; pair with a visible `FieldLabel` or
 * `<label>`.
 * Renders a `<span>` element and a hidden `<input>` beside.
 */
function Radio<Value = string>({ className, ...props }: RadioProps<Value>) {
  return (
    <BaseRadio.Root<Value>
      className={(state) =>
        cn(
          'inline-flex size-4 shrink-0 touch-manipulation items-center justify-center rounded-full p-0',
          'border border-components-radio-border bg-components-radio-bg shadow-xs shadow-shadow-shadow-3',
          'hover:border-components-radio-border-hover hover:bg-components-radio-bg-hover',
          checkedControlFocusClassName,
          'data-checked:border-[5px] data-checked:border-components-radio-border-checked data-checked:hover:border-components-radio-border-checked-hover',
          'data-readonly:not-data-disabled:cursor-default data-readonly:not-data-disabled:hover:border-components-radio-border data-readonly:not-data-disabled:hover:bg-components-radio-bg',
          'data-readonly:not-data-disabled:data-checked:hover:border-components-radio-border-checked',
          'data-disabled:cursor-not-allowed data-disabled:border-components-radio-border-disabled data-disabled:bg-components-radio-bg-disabled',
          'data-disabled:hover:border-components-radio-border-disabled data-disabled:hover:bg-components-radio-bg-disabled',
          'data-disabled:data-checked:border-[5px] data-disabled:data-checked:border-components-radio-border-checked-disabled',
          'data-disabled:data-checked:hover:border-components-radio-border-checked-disabled',
          resolveClassName(className, state),
        )
      }
      {...props}
    />
  )
}

type RadioSkeletonProps = SkeletonProps

/**
 * A loading placeholder in the shape of a radio button, hidden from assistive technology.
 * Renders a `<span>` element.
 */
function RadioSkeleton({ className, ...props }: RadioSkeletonProps) {
  return <Skeleton {...props} className={cn('size-4 rounded-full', className)} />
}

export { Radio, RadioControl, RadioGroup, RadioItem, RadioSkeleton }

export type {
  RadioControlProps,
  RadioGroupChangeEventDetails,
  RadioGroupChangeEventReason,
  RadioGroupProps,
  RadioItemProps,
  RadioProps,
  RadioSkeletonProps,
}
