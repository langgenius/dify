import type { InputHTMLAttributes } from 'react'

/**
 * Input attributes for any password-type value that is not the user's own Dify sign-in password,
 * such as API keys, tokens, third-party service passwords, and secret environment variables. They
 * mask the value and keep browsers and password managers from filling or saving the Dify account
 * password in it. Spread them last on a custom input that holds such a value; use dify-ui
 * `PasswordField` for the user's own Dify account password.
 */
export const secretInputProps = {
  type: 'password',
  autoComplete: 'new-password',
  'data-1p-ignore': 'true',
  'data-lpignore': 'true',
  'data-bwignore': 'true',
  'data-form-type': 'other',
} as const satisfies InputHTMLAttributes<HTMLInputElement> & {
  [attribute: `data-${string}`]: string
}
