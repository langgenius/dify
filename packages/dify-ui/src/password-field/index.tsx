'use client'

import type { InputGroupProps } from '../input-group'
import { Input as BaseInput } from '@base-ui/react/input'
import * as React from 'react'
import { cn } from '../cn'
import { IconButton } from '../icon-button'
import { InputGroup, InputGroupAddon } from '../input-group'
import { textControlGroupInputClassName } from '../internal/form-control'
import { resolveClassName } from '../internal/resolve-class-name'

type PasswordFieldContextValue = {
  visible: boolean
  setVisible: React.Dispatch<React.SetStateAction<boolean>>
  disabled: boolean
}

const PasswordFieldContext = React.createContext<PasswordFieldContextValue | null>(null)

function usePasswordFieldContext() {
  const context = React.useContext(PasswordFieldContext)
  if (!context) throw new Error('PasswordField parts must be placed within <PasswordField>.')
  return context
}

type PasswordFieldProps = InputGroupProps & {
  /**
   * Whether the input and the visibility toggle should ignore user interaction.
   * @default false
   */
  disabled?: boolean
}

/**
 * A compound password input with a built-in visibility toggle on the `InputGroup` surface.
 * Renders a `<div>` element.
 *
 * Only for the user's own account password on this site. Do not use it for other sensitive values
 * such as API keys or tokens: browsers would fill and save them as the site password.
 *
 * Upstream: [Base UI Input](https://base-ui.com/react/components/input)
 */
function PasswordField({ disabled = false, ...props }: PasswordFieldProps) {
  const [visible, setVisible] = React.useState(false)
  const contextValue = React.useMemo(() => ({ visible, setVisible, disabled }), [visible, disabled])

  return (
    <PasswordFieldContext.Provider value={contextValue}>
      <InputGroup {...props} />
    </PasswordFieldContext.Provider>
  )
}

type PasswordFieldInputProps = Omit<
  BaseInput.Props,
  'autoComplete' | 'render' | 'size' | 'type'
> & {
  /**
   * Tells password managers whether the field signs in with an existing password or sets a new
   * one.
   */
  autoComplete: 'current-password' | 'new-password'
}

/**
 * The password input inside `PasswordField`; requires `autoComplete` (`'current-password'` or
 * `'new-password'`).
 * Renders an `<input>` element.
 */
function PasswordFieldInput({ className, disabled, ...props }: PasswordFieldInputProps) {
  const { visible, disabled: rootDisabled } = usePasswordFieldContext()

  return (
    <BaseInput
      spellCheck={false}
      autoCapitalize="off"
      autoCorrect="off"
      {...props}
      type={visible ? 'text' : 'password'}
      disabled={rootDisabled || disabled}
      className={(state) =>
        cn(textControlGroupInputClassName, 'px-3', resolveClassName(className, state))
      }
    />
  )
}

type PasswordFieldToggleProps = {
  /**
   * Names the toggle for assistive technology.
   */
  'aria-label': string
  /**
   * Whether the toggle should ignore user interaction.
   * Also disabled when the surrounding `PasswordField` is disabled.
   * @default false
   */
  disabled?: boolean
}

/**
 * An inline-end add-on containing an icon button that toggles password visibility; requires
 * `aria-label`.
 * Renders a `<div>` element containing a `<button>`.
 */
function PasswordFieldToggle({ disabled, ...props }: PasswordFieldToggleProps) {
  const { visible, setVisible, disabled: rootDisabled } = usePasswordFieldContext()

  return (
    <InputGroupAddon align="inline-end">
      <IconButton
        {...props}
        aria-pressed={visible}
        disabled={rootDisabled || disabled}
        onMouseDown={(event) => {
          if (event.button === 0) event.preventDefault()
        }}
        onClick={() => setVisible((current) => !current)}
      >
        <span
          aria-hidden="true"
          className={visible ? 'i-dify-ui-ri-eye-off-line size-4' : 'i-dify-ui-ri-eye-line size-4'}
        />
      </IconButton>
    </InputGroupAddon>
  )
}

export { PasswordField, PasswordFieldInput, PasswordFieldToggle }
export type { PasswordFieldInputProps, PasswordFieldProps, PasswordFieldToggleProps }
