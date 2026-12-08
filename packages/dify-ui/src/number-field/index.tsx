'use client'

import type * as React from 'react'
import type { NonNullableVariantProps } from '../internal/variant-props'
import { NumberField as BaseNumberField } from '@base-ui/react/number-field'
import { cva } from 'class-variance-authority'
import { cn } from '../cn'
import { insetFocusRingClassName } from '../internal/focus'
import { textControlGroupClassName } from '../internal/form-control'
import { resolveClassName } from '../internal/resolve-class-name'

/**
 * Groups all parts of a numeric input with increment and decrement controls.
 * Renders a `<div>` element.
 *
 * Upstream: [Base UI Number Field](https://base-ui.com/react/components/number-field)
 */
const NumberField = BaseNumberField.Root
type NumberFieldProps = BaseNumberField.Root.Props
type NumberFieldChangeEventReason = BaseNumberField.Root.ChangeEventReason
type NumberFieldChangeEventDetails = BaseNumberField.Root.ChangeEventDetails
type NumberFieldCommitEventReason = BaseNumberField.Root.CommitEventReason
type NumberFieldCommitEventDetails = BaseNumberField.Root.CommitEventDetails

const numberFieldGroupVariants = cva(
  [textControlGroupClassName, 'group/number-field items-stretch overflow-hidden'],
  {
    variants: {
      /**
       * The corner radius of the group.
       * Pass the same size to the parts inside it.
       * @default 'medium'
       */
      size: {
        medium: 'rounded-lg',
        large: 'rounded-[10px]',
      },
    },
    defaultVariants: {
      size: 'medium',
    },
  },
)
type NumberFieldSize = NonNullable<NonNullableVariantProps<typeof numberFieldGroupVariants>['size']>

type NumberFieldGroupProps = BaseNumberField.Group.Props &
  NonNullableVariantProps<typeof numberFieldGroupVariants>

function NumberFieldGroup({ className, size = 'medium', ...props }: NumberFieldGroupProps) {
  return (
    <BaseNumberField.Group
      className={(state) =>
        cn(numberFieldGroupVariants({ size }), resolveClassName(className, state))
      }
      {...props}
    />
  )
}

const numberFieldInputVariants = cva(
  [
    'w-0 min-w-0 flex-1 appearance-none border-0 bg-transparent text-components-input-text-filled caret-primary-600 outline-hidden',
    'placeholder:text-components-input-text-placeholder',
    'disabled:cursor-not-allowed disabled:text-components-input-text-filled-disabled disabled:placeholder:text-components-input-text-disabled',
    'enabled:data-readonly:cursor-default',
  ],
  {
    variants: {
      /**
       * The padding and type scale of the input.
       * Match the size of the surrounding group.
       * @default 'medium'
       */
      size: {
        medium: 'px-3 py-1.75 system-sm-regular',
        large: 'px-4 py-1.75 system-md-regular',
      },
    },
    defaultVariants: {
      size: 'medium',
    },
  },
)

type NumberFieldInputProps = Omit<BaseNumberField.Input.Props, 'size'> &
  NonNullableVariantProps<typeof numberFieldInputVariants>

function NumberFieldInput({ className, size = 'medium', ...props }: NumberFieldInputProps) {
  return (
    <BaseNumberField.Input
      className={(state) =>
        cn(numberFieldInputVariants({ size }), resolveClassName(className, state))
      }
      {...props}
    />
  )
}

const numberFieldUnitVariants = cva(
  'flex shrink-0 items-center self-stretch system-sm-regular text-text-tertiary',
  {
    variants: {
      /**
       * The end padding of the unit.
       * Match the size of the surrounding group.
       * @default 'medium'
       */
      size: {
        medium: 'pe-2',
        large: 'pe-2.5',
      },
    },
    defaultVariants: {
      size: 'medium',
    },
  },
)

type NumberFieldUnitProps = React.ComponentProps<'span'> &
  NonNullableVariantProps<typeof numberFieldUnitVariants>

/**
 * A unit label, such as `px` or `%`, shown after the input inside the group.
 * Renders a `<span>` element.
 */
function NumberFieldUnit({ className, size = 'medium', ...props }: NumberFieldUnitProps) {
  return <span className={cn(numberFieldUnitVariants({ size }), className)} {...props} />
}

const numberFieldControlsVariants = cva(
  'flex w-6 shrink-0 flex-col items-stretch border-s border-divider-subtle bg-transparent text-text-tertiary',
)

type NumberFieldControlsProps = React.ComponentProps<'div'>

/**
 * A stacked column that holds the increment and decrement buttons at the end of the group.
 * Renders a `<div>` element.
 */
function NumberFieldControls({ className, ...props }: NumberFieldControlsProps) {
  return <div className={cn(numberFieldControlsVariants(), className)} {...props} />
}

const numberFieldControlButtonVariants = cva(
  [
    'flex touch-manipulation items-center justify-center text-text-tertiary select-none',
    'hover:bg-components-input-bg-hover focus-visible:bg-components-input-bg-hover',
    insetFocusRingClassName,
    'disabled:cursor-not-allowed disabled:hover:bg-transparent disabled:focus-visible:bg-transparent',
    'group-data-disabled/number-field:cursor-not-allowed hover:group-data-disabled/number-field:bg-transparent focus-visible:group-data-disabled/number-field:bg-transparent',
    'group-data-readonly/number-field:cursor-default hover:group-data-readonly/number-field:bg-transparent focus-visible:group-data-readonly/number-field:bg-transparent',
  ],
  {
    variants: {
      /**
       * The size of the button.
       * Match the size of the surrounding group.
       * @default 'medium'
       */
      size: {
        medium: '',
        large: '',
      },
      direction: {
        increment: '',
        decrement: '',
      },
    },
    compoundVariants: [
      {
        size: 'medium',
        direction: 'increment',
        className: 'pt-0.75',
      },
      {
        size: 'medium',
        direction: 'decrement',
        className: 'pb-0.75',
      },
      {
        size: 'large',
        direction: 'increment',
        className: 'pt-1.25',
      },
      {
        size: 'large',
        direction: 'decrement',
        className: 'pb-1.25',
      },
    ],
    defaultVariants: {
      size: 'medium',
      direction: 'increment',
    },
  },
)

type NumberFieldButtonVariantProps = Omit<
  NonNullableVariantProps<typeof numberFieldControlButtonVariants>,
  'direction'
>

type NumberFieldIncrementProps = BaseNumberField.Increment.Props & NumberFieldButtonVariantProps
type NumberFieldDecrementProps = BaseNumberField.Decrement.Props & NumberFieldButtonVariantProps

const incrementAriaLabel = 'Increment value'
const decrementAriaLabel = 'Decrement value'

function NumberFieldIncrement({
  className,
  children,
  size = 'medium',
  ...props
}: NumberFieldIncrementProps) {
  return (
    <BaseNumberField.Increment
      {...props}
      aria-label={
        props['aria-label'] ?? (props['aria-labelledby'] ? undefined : incrementAriaLabel)
      }
      className={(state) =>
        cn(
          numberFieldControlButtonVariants({ size, direction: 'increment' }),
          resolveClassName(className, state),
        )
      }
    >
      {children ?? <span aria-hidden="true" className="i-dify-ui-ri-arrow-up-s-line size-3" />}
    </BaseNumberField.Increment>
  )
}

function NumberFieldDecrement({
  className,
  children,
  size = 'medium',
  ...props
}: NumberFieldDecrementProps) {
  return (
    <BaseNumberField.Decrement
      {...props}
      aria-label={
        props['aria-label'] ?? (props['aria-labelledby'] ? undefined : decrementAriaLabel)
      }
      className={(state) =>
        cn(
          numberFieldControlButtonVariants({ size, direction: 'decrement' }),
          resolveClassName(className, state),
        )
      }
    >
      {children ?? <span aria-hidden="true" className="i-dify-ui-ri-arrow-down-s-line size-3" />}
    </BaseNumberField.Decrement>
  )
}

export {
  NumberField,
  NumberFieldControls,
  NumberFieldDecrement,
  NumberFieldGroup,
  NumberFieldIncrement,
  NumberFieldInput,
  NumberFieldUnit,
}
export type {
  NumberFieldChangeEventDetails,
  NumberFieldChangeEventReason,
  NumberFieldCommitEventDetails,
  NumberFieldCommitEventReason,
  NumberFieldControlsProps,
  NumberFieldDecrementProps,
  NumberFieldGroupProps,
  NumberFieldIncrementProps,
  NumberFieldInputProps,
  NumberFieldProps,
  NumberFieldSize,
  NumberFieldUnitProps,
}
