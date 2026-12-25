import { useEffect } from 'react'
import { reportOAuthRegistration } from './oauth-registration-attribution'

/** Reports the account that an OAuth sign-in has just created. */
export function OAuthRegistrationAnalytics() {
  useEffect(() => {
    reportOAuthRegistration('console')
  }, [])

  return null
}
