'use client'

import { buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import { SignInPrompt } from '@/features/auth-consent/sign-in-prompt'

type Props = {
  userCode: string
  ssoAvailable: boolean
}

/**
 * Chooser renders the two-button device-auth login selector. The account button signs in through
 * /signin, and every account login method returns here. The SSO button hits
 * /openapi/v1/oauth/device/sso-initiate directly; the SSO branch skips /signin entirely.
 */
const Chooser = ({ userCode, ssoAvailable }: Props) => {
  const { t } = useTranslation(['deviceFlow'])
  const deviceReturnPath = `/device?user_code=${encodeURIComponent(userCode)}`

  return (
    <SignInPrompt
      returnUrl={deviceReturnPath}
      label={
        <>
          <span aria-hidden="true" className="i-ri-user-3-line h-4 w-4" />
          {t(($) => $['chooser.signInAccount'])}
        </>
      }
    >
      {ssoAvailable && (
        <a
          href={`/openapi/v1/oauth/device/sso-initiate?user_code=${encodeURIComponent(userCode)}`}
          className={cn(buttonVariants({ variant: 'secondary', size: 'large' }), 'w-full')}
        >
          <span aria-hidden="true" className="i-ri-shield-line h-4 w-4" />
          {t(($) => $['chooser.signInSSO'])}
        </a>
      )}
    </SignInPrompt>
  )
}

export default Chooser
