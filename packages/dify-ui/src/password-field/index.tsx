'use client'

import type { AccessibleName } from '../internal/accessible-name'
import type { NonNullableVariantProps } from '../internal/variant-props'
import { PasswordFieldPreview as BasePasswordField } from '@base-ui/react/password-field'
import { cva } from 'class-variance-authority'
import * as React from 'react'
import { cn } from '../cn'
import { iconButtonVariants } from '../icon-button'
import { textControlGroupClassName, textControlGroupInputClassName } from '../internal/form-control'
import { resolveClassName } from '../internal/resolve-class-name'

/**
 * Provides the revealed state and the disabled state to the other parts.
 * Doesn't render its own HTML element.
 *
 * Upstream: [Base UI Password Field](https://base-ui.com/react/components/password-field)
 */
const PasswordField = BasePasswordField.Root
type PasswordFieldProps = BasePasswordField.Root.Props
type PasswordFieldChangeEventReason = BasePasswordField.Root.ChangeEventReason
type PasswordFieldChangeEventDetails = BasePasswordField.Root.ChangeEventDetails

// Same size scale as `InputGroup`; keep them aligned.
const passwordFieldGroupVariants = cva(
  [
    textControlGroupClassName,
    'relative items-center overflow-hidden',
    'has-[input[readonly]]:cursor-default has-[input[readonly]]:not-data-disabled:not-data-invalid:hover:border-transparent has-[input[readonly]]:not-data-disabled:not-data-invalid:hover:bg-components-input-bg-normal has-[input[readonly]]:not-data-disabled:not-data-invalid:has-[input:focus]:bg-components-input-bg-normal',
  ],
  {
    variants: {
      /**
       * The size of the group and the input and toggle inside it.
       * @default 'md'
       */
      size: {
        sm: 'rounded-md',
        md: 'rounded-lg',
        lg: 'rounded-[10px]',
      },
    },
    defaultVariants: {
      size: 'md',
    },
  },
)

type PasswordFieldSize = NonNullable<
  NonNullableVariantProps<typeof passwordFieldGroupVariants>['size']
>

const PasswordFieldGroupSizeContext = React.createContext<PasswordFieldSize>('md')

type PasswordFieldGroupProps = BasePasswordField.Group.Props &
  NonNullableVariantProps<typeof passwordFieldGroupVariants>
type PasswordFieldInputChangeEventReason = BasePasswordField.Input.ChangeEventReason
type PasswordFieldInputChangeEventDetails = BasePasswordField.Input.ChangeEventDetails

/**
 * The field surface around the input and the toggle.
 * Renders a `<div>` element.
 */
function PasswordFieldGroup({ className, size = 'md', ...props }: PasswordFieldGroupProps) {
  return (
    <PasswordFieldGroupSizeContext value={size}>
      <BasePasswordField.Group
        className={(state) =>
          cn(passwordFieldGroupVariants({ size }), resolveClassName(className, state))
        }
        {...props}
      />
    </PasswordFieldGroupSizeContext>
  )
}

type PasswordFieldInputProps = Omit<
  BasePasswordField.Input.Props,
  'autoComplete' | 'render' | 'size'
> & {
  /**
   * Tells password managers whether the field signs in with an existing password or sets a new
   * one.
   */
  autoComplete: 'current-password' | 'new-password'
}

const passwordFieldInputVariants = cva(textControlGroupInputClassName, {
  variants: {
    size: {
      sm: 'py-0.75 ps-2 pe-6 system-xs-regular',
      md: 'py-1.75 ps-3 pe-7 system-sm-regular',
      lg: 'py-1.75 ps-4 pe-8.5 system-md-regular',
    } satisfies Record<PasswordFieldSize, string>,
  },
  defaultVariants: {
    size: 'md',
  },
})

/**
 * The password input; requires `autoComplete` (`'current-password'` or `'new-password'`).
 * Renders an `<input>` element.
 */
function PasswordFieldInput({ className, ...props }: PasswordFieldInputProps) {
  const size = React.use(PasswordFieldGroupSizeContext)
  return (
    <BasePasswordField.Input
      {...props}
      className={(state) =>
        cn(passwordFieldInputVariants({ size }), resolveClassName(className, state))
      }
    />
  )
}

type PasswordFieldToggleProps = Omit<
  BasePasswordField.Toggle.Props,
  'aria-label' | 'aria-labelledby' | 'children' | 'nativeButton' | 'render'
> &
  AccessibleName

const passwordFieldToggleVariants = cva('absolute top-1/2 -translate-y-1/2 *:[grid-area:1/1]', {
  variants: {
    size: {
      sm: [
        iconButtonVariants({ size: 'sm' }),
        'end-0.5 grid place-items-center -outline-offset-2 *:size-3.5',
      ],
      md: [iconButtonVariants({ size: 'md' }), 'end-0.75 grid place-items-center *:size-3.5'],
      lg: [iconButtonVariants({ size: 'md' }), 'end-1.5 grid place-items-center *:size-4'],
    } satisfies Record<PasswordFieldSize, string[]>,
  },
  defaultVariants: {
    size: 'md',
  },
})

const indicatorClassName =
  'transition-[opacity,scale,filter] duration-150 ease-out data-starting-style:scale-50 data-starting-style:opacity-0 data-starting-style:blur-[2px] data-ending-style:scale-50 data-ending-style:opacity-0 data-ending-style:blur-[2px] motion-reduce:transition-none'

/**
 * An icon button that reveals or masks the password; requires an accessible name that stays the
 * same in both states, while `aria-pressed` reports the state.
 * Renders a `<button>` element.
 */
function PasswordFieldToggle({ className, ...props }: PasswordFieldToggleProps) {
  const size = React.use(PasswordFieldGroupSizeContext)
  return (
    <BasePasswordField.Toggle
      {...props}
      className={(state) =>
        cn(passwordFieldToggleVariants({ size }), resolveClassName(className, state))
      }
    >
      <BasePasswordField.ToggleIndicator
        match="off"
        className={cn('i-dify-ui-ri-eye-line', indicatorClassName)}
      />
      <BasePasswordField.ToggleIndicator
        match="on"
        className={cn('i-dify-ui-ri-eye-off-line', indicatorClassName)}
      />
    </BasePasswordField.Toggle>
  )
}

export { PasswordField, PasswordFieldGroup, PasswordFieldInput, PasswordFieldToggle }
export type {
  PasswordFieldChangeEventDetails,
  PasswordFieldChangeEventReason,
  PasswordFieldGroupProps,
  PasswordFieldInputChangeEventDetails,
  PasswordFieldInputChangeEventReason,
  PasswordFieldInputProps,
  PasswordFieldProps,
  PasswordFieldToggleProps,
}
