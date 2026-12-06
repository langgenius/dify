'use client'

import type { InputProps } from '@langgenius/dify-ui/input'
import type { ReactNode } from 'react'
import { Input } from '@langgenius/dify-ui/input'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'

export type SecretInputProps = Omit<InputProps, 'autoComplete' | 'className' | 'type'> & {
  /**
   * Classes for the field surface.
   */
  className?: string
  /**
   * Content shown at the end of the field, such as a copy button or a status icon. While the prop
   * is set, the field keeps the same structure even when the content is `null`, so the input is not
   * remounted when the content appears or goes away.
   */
  endAddon?: ReactNode
}

/**
 * A masked input for any password-type value that is not the user's own Dify sign-in password,
 * such as API keys, tokens, third-party service passwords, and secret environment variables. It
 * keeps browsers and password managers from filling or saving the Dify account password in it.
 * Use dify-ui `PasswordField` for the user's own Dify account password.
 */
export function SecretInput({ className, endAddon, ...props }: SecretInputProps) {
  const inputProps = {
    ...props,
    type: 'password',
    autoComplete: 'new-password',
    'data-1p-ignore': 'true',
    'data-lpignore': 'true',
    'data-bwignore': 'true',
    'data-form-type': 'other',
  }

  if (endAddon === undefined) return <Input {...inputProps} className={className} />

  return (
    <InputGroup className={className}>
      <InputGroupInput {...inputProps} />
      {endAddon != null && endAddon !== false && (
        <InputGroupAddon align="inline-end" className="has-[button]:pe-0.5">
          {endAddon}
        </InputGroupAddon>
      )}
    </InputGroup>
  )
}
