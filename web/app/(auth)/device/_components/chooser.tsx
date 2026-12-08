'use client'

import { buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import { setPostLoginRedirect } from '@/app/(auth)/signin/_utils/post-login-redirect'
import Link from '@/next/link'

type Props = {
  userCode: string
  ssoAvailable: boolean
}

/**
 * Chooser renders the two-button device-auth login selector. Account button
 * seeds postLoginRedirect + navigates to /signin so every existing account
 * login method (password / email-code / social OAuth / account-SSO) flows
 * through its usual plumbing. SSO button hits /openapi/v1/oauth/device/sso-initiate
 * directly — the SSO branch skips /signin entirely.
 *
 * Password and email-code sign-in read the stored return path after login.
 * Social OAuth still lands on the default post-login page; threading that
 * path through the full-page callback is a follow-up.
 */
const Chooser = ({ userCode, ssoAvailable }: Props) => {
  const { t } = useTranslation(['deviceFlow'])
  const deviceReturnPath = `/device?user_code=${encodeURIComponent(userCode)}`

  return (
    <div className="flex flex-col gap-3">
      <Link
        href="/signin"
        className={cn(buttonVariants({ variant: 'primary', size: 'large' }), 'w-full')}
        onClick={() => setPostLoginRedirect(deviceReturnPath)}
      >
        <span className="i-ri-user-3-line h-4 w-4" />
        {t(($) => $['chooser.signInAccount'])}
      </Link>
      {ssoAvailable && (
        <a
          href={`/openapi/v1/oauth/device/sso-initiate?user_code=${encodeURIComponent(userCode)}`}
          className={cn(buttonVariants({ variant: 'secondary', size: 'large' }), 'w-full')}
        >
          <span className="i-ri-shield-line h-4 w-4" />
          {t(($) => $['chooser.signInSSO'])}
        </a>
      )}
    </div>
  )
}

export default Chooser
