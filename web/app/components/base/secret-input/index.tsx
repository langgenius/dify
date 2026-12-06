'use client'

import type { PasswordFieldInputProps } from '@langgenius/dify-ui/password-field'
import type { ReactNode } from 'react'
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
   * Extra inline-end add-ons placed after the visibility toggle, such as a copy button.
   */
  children?: ReactNode
}

/**
 * A masked input for third-party secrets such as API keys, tokens, and service passwords.
 * Keeps password managers from offering or saving the Dify account password in it.
 * Use `PasswordField` for the user's own Dify account password.
 */
export function SecretInput({ className, children, disabled, ...props }: SecretInputProps) {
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
      {children}
    </PasswordField>
  )
}
