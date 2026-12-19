'use client'

import type { NonNullableVariantProps } from '../internal/variant-props'
import { NumberField as BaseNumberField } from '@base-ui/react/number-field'
import { cva } from 'class-variance-authority'
import * as React from 'react'
import { cn } from '../cn'
import { insetFocusRingClassName } from '../internal/focus'
import {
  textControlGroupClassName,
  textControlRadiusBySize,
  textControlTypeBySize,
} from '../internal/form-control'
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
       * The size of the group and the parts inside it.
       * @default 'md'
       */
      size: textControlRadiusBySize,
    },
    defaultVariants: {
      size: 'md',
    },
  },
)
type NumberFieldSize = NonNullable<NonNullableVariantProps<typeof numberFieldGroupVariants>['size']>

const NumberFieldGroupSizeContext = React.createContext<NumberFieldSize>('md')

type NumberFieldGroupProps = BaseNumberField.Group.Props &
  NonNullableVariantProps<typeof numberFieldGroupVariants>

function NumberFieldGroup({ className, size = 'md', ...props }: NumberFieldGroupProps) {
  return (
    <NumberFieldGroupSizeContext value={size}>
      <BaseNumberField.Group
        className={(state) =>
          cn(numberFieldGroupVariants({ size }), resolveClassName(className, state))
        }
        {...props}
      />
    </NumberFieldGroupSizeContext>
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
      size: {
        sm: `${textControlTypeBySize.sm} px-2`,
        md: `${textControlTypeBySize.md} px-3`,
        lg: `${textControlTypeBySize.lg} px-4`,
      } satisfies Record<NumberFieldSize, string>,
    },
    defaultVariants: {
      size: 'md',
    },
  },
)

type NumberFieldInputProps = Omit<BaseNumberField.Input.Props, 'size'>

function NumberFieldInput({ className, ...props }: NumberFieldInputProps) {
  const size = React.use(NumberFieldGroupSizeContext)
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
      size: {
        sm: '-ms-0.75 pe-1.75',
        md: '-ms-1.5 pe-2.5',
        lg: '-ms-2 pe-3.5',
      } satisfies Record<NumberFieldSize, string>,
    },
    defaultVariants: {
      size: 'md',
    },
  },
)

type NumberFieldUnitProps = React.ComponentProps<'span'>

/**
 * A unit label, such as `px` or `%`, shown after the input inside the group.
 * Renders a `<span>` element.
 */
function NumberFieldUnit({ className, ...props }: NumberFieldUnitProps) {
  const size = React.use(NumberFieldGroupSizeContext)
  return <span className={cn(numberFieldUnitVariants({ size }), className)} {...props} />
}

const numberFieldControlsVariants = cva(
  'flex shrink-0 flex-col items-stretch border-s border-divider-subtle bg-transparent text-text-tertiary',
  {
    variants: {
      size: {
        sm: 'w-5',
        md: 'w-6',
        lg: 'w-6',
      } satisfies Record<NumberFieldSize, string>,
    },
    defaultVariants: {
      size: 'md',
    },
  },
)

type NumberFieldControlsProps = React.ComponentProps<'div'>

/**
 * A stacked column that holds the increment and decrement buttons at the end of the group.
 * Renders a `<div>` element.
 */
function NumberFieldControls({ className, ...props }: NumberFieldControlsProps) {
  const size = React.use(NumberFieldGroupSizeContext)
  return <div className={cn(numberFieldControlsVariants({ size }), className)} {...props} />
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
      size: {
        sm: 'min-h-0 grow basis-0',
        md: '',
        lg: '',
      } satisfies Record<NumberFieldSize, string>,
      direction: {
        increment: '',
        decrement: '',
      },
    },
    compoundVariants: [
      {
        size: 'md',
        direction: 'increment',
        className: 'pt-0.75',
      },
      {
        size: 'md',
        direction: 'decrement',
        className: 'pb-0.75',
      },
      {
        size: 'lg',
        direction: 'increment',
        className: 'pt-1.25',
      },
      {
        size: 'lg',
        direction: 'decrement',
        className: 'pb-1.25',
      },
    ],
    defaultVariants: {
      size: 'md',
      direction: 'increment',
    },
  },
)

type NumberFieldIncrementProps = BaseNumberField.Increment.Props
type NumberFieldDecrementProps = BaseNumberField.Decrement.Props

const incrementAriaLabel = 'Increment value'
const decrementAriaLabel = 'Decrement value'

function NumberFieldIncrement({ className, children, ...props }: NumberFieldIncrementProps) {
  const size = React.use(NumberFieldGroupSizeContext)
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

function NumberFieldDecrement({ className, children, ...props }: NumberFieldDecrementProps) {
  const size = React.use(NumberFieldGroupSizeContext)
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
