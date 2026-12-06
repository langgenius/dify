'use client'

import type { PasswordFieldInputProps } from '@langgenius/dify-ui/password-field'
import type { ReactNode } from 'react'
import { InputGroupAddon } from '@langgenius/dify-ui/input-group'
import {
  PasswordField,
  PasswordFieldInput,
  PasswordFieldToggle,
} from '@langgenius/dify-ui/password-field'
import { useTranslation } from 'react-i18next'

export type SecretInputProps = Omit<PasswordFieldInputProps, 'autoComplete' | 'className'> & {
  /**
   * Classes for the field surface around the input and its add-ons.
   */
  className?: string
  /**
   * Content shown at the end of the field after the visibility toggle, such as a copy button or a
   * status icon.
   */
  endAddon?: ReactNode
}

/**
 * A masked input for third-party secrets such as API keys, tokens, and service passwords.
 * Keeps password managers from offering or saving the Dify account password in it.
 * Use `PasswordField` for the user's own Dify account password.
 */
export function SecretInput({ className, endAddon, disabled, ...props }: SecretInputProps) {
  const { t } = useTranslation(['common'])

  return (
    <PasswordField className={className} disabled={disabled}>
      <PasswordFieldInput
        {...props}
        autoComplete="new-password"
        data-1p-ignore="true"
        data-lpignore="true"
        data-bwignore="true"
        data-form-type="other"
      />
      <PasswordFieldToggle aria-label={t(($) => $['operation.showSecret'], { ns: 'common' })} />
      {endAddon && (
        <InputGroupAddon align="inline-end" className="ps-0 has-[button]:pe-0.5">
          {endAddon}
        </InputGroupAddon>
      )}
    </PasswordField>
  )
}
