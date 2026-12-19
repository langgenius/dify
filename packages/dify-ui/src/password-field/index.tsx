'use client'

import type { AccessibleName } from '../internal/accessible-name'
import { PasswordFieldPreview as BasePasswordField } from '@base-ui/react/password-field'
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

type PasswordFieldGroupProps = BasePasswordField.Group.Props
type PasswordFieldInputChangeEventReason = BasePasswordField.Input.ChangeEventReason
type PasswordFieldInputChangeEventDetails = BasePasswordField.Input.ChangeEventDetails

/**
 * The field surface around the input and the toggle.
 * Renders a `<div>` element.
 */
function PasswordFieldGroup({ className, ...props }: PasswordFieldGroupProps) {
  return (
    <BasePasswordField.Group
      className={(state) =>
        cn(
          textControlGroupClassName,
          'relative items-center overflow-hidden rounded-lg',
          'has-[input[readonly]]:cursor-default has-[input[readonly]]:not-data-disabled:not-data-invalid:hover:border-transparent has-[input[readonly]]:not-data-disabled:not-data-invalid:hover:bg-components-input-bg-normal has-[input[readonly]]:not-data-disabled:not-data-invalid:has-[input:focus]:bg-components-input-bg-normal',
          resolveClassName(className, state),
        )
      }
      {...props}
    />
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

/**
 * The password input; requires `autoComplete` (`'current-password'` or `'new-password'`).
 * Renders an `<input>` element.
 */
function PasswordFieldInput({ className, ...props }: PasswordFieldInputProps) {
  return (
    <BasePasswordField.Input
      {...props}
      className={(state) =>
        cn(textControlGroupInputClassName, 'ps-3 pe-9', resolveClassName(className, state))
      }
    />
  )
}

type PasswordFieldToggleProps = Omit<
  BasePasswordField.Toggle.Props,
  'aria-label' | 'aria-labelledby' | 'children' | 'nativeButton' | 'render'
> &
  AccessibleName

const indicatorClassName =
  'size-4 transition-[opacity,scale,filter] duration-150 ease-out data-starting-style:scale-50 data-starting-style:opacity-0 data-starting-style:blur-[2px] data-ending-style:scale-50 data-ending-style:opacity-0 data-ending-style:blur-[2px] motion-reduce:transition-none'

/**
 * An icon button that reveals or masks the password; requires an accessible name that stays the
 * same in both states, while `aria-pressed` reports the state.
 * Renders a `<button>` element.
 */
function PasswordFieldToggle({ className, ...props }: PasswordFieldToggleProps) {
  return (
    <BasePasswordField.Toggle
      {...props}
      className={(state) =>
        cn(
          iconButtonVariants({ size: 'md' }),
          'absolute end-2 top-1/2 grid -translate-y-1/2 *:[grid-area:1/1]',
          resolveClassName(className, state),
        )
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
