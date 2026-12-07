'use client'

import type { InputProps } from '@langgenius/dify-ui/input'
import { Input } from '@langgenius/dify-ui/input'
import { secretInputProps } from './secret-input-props'

export type SecretInputProps = Omit<InputProps, 'autoComplete' | 'type'>

/**
 * A dify-ui `Input` with `secretInputProps`, for any password-type value that is not the user's
 * own Dify sign-in password. Use dify-ui `PasswordField` for the user's own Dify account password.
 */
export function SecretInput(props: SecretInputProps) {
  return <Input {...props} {...secretInputProps} />
}
