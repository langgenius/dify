import { Button } from '@langgenius/dify-ui/button'
import { Input } from '@langgenius/dify-ui/input'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useSearchParams } from 'react-router'
import { useLocale } from '#i18n'
import { COUNT_DOWN_TIME_MS, useSetCountdownLeftTime } from '@/app/components/signin/storage'
import { toast } from '@/app/notifications'
import { reportRequestError } from '@/app/query-error-toast'
import { emailRegex } from '@/config'
import { webAppClient } from '@/service/webapp'
import { getClientLoginFallback } from '@/utils/login-redirect'
import { replaceLoginRedirect } from '@/utils/login-redirect.client'
import { runWithCleanup } from '@/utils/run-with-cleanup'
import { basePath } from '@/utils/var'
import { resolveWebAppLoginRedirect } from '../login-redirect'

type MailAndCodeAuthProps = {
  email: string
  onEmailChange: (email: string) => void
}

export default function MailAndCodeAuth({ email, onEmailChange }: MailAndCodeAuthProps) {
  const { t } = useTranslation(['login'])
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const [loading, setLoading] = useState(false)
  const locale = useLocale()
  const setCountdownLeftTime = useSetCountdownLeftTime()
  const redirectUrl = searchParams.get('redirect_url')

  useEffect(() => {
    if (!resolveWebAppLoginRedirect(redirectUrl, window.location.origin))
      replaceLoginRedirect(getClientLoginFallback(), navigate, basePath)
  }, [redirectUrl, navigate])

  const handleGetEMailVerificationCode = async () => {
    const loginRedirect = resolveWebAppLoginRedirect(redirectUrl, window.location.origin)
    if (!loginRedirect) {
      replaceLoginRedirect(getClientLoginFallback(), navigate, basePath)
      return
    }
    return await runWithCleanup(
      async () => {
        try {
          if (!email) {
            toast.error(t(($) => $['error.emailEmpty'], { ns: 'login' }))
            return
          }

          if (!emailRegex.test(email)) {
            toast.error(t(($) => $['error.emailInValid'], { ns: 'login' }))
            return
          }
          setLoading(true)
          const ret = await webAppClient.emailCodeLogin.post({
            body: { email, language: locale },
          })
          if (ret.result === 'success') {
            setCountdownLeftTime(`${COUNT_DOWN_TIME_MS}`)
            const params = new URLSearchParams(searchParams)
            params.set('email', encodeURIComponent(email))
            params.set('token', encodeURIComponent(ret.data))
            params.set('redirect_url', loginRedirect.target.href)
            void navigate(`/webapp-signin/check-code?${params.toString()}`)
          }
        } catch (error) {
          reportRequestError(error)
        }
      },
      () => {
        setLoading(false)
      },
    )
  }

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        void handleGetEMailVerificationCode()
      }}
    >
      <div className="mb-2">
        <label htmlFor="email" className="my-2 system-md-semibold text-text-secondary">
          {t(($) => $.email, { ns: 'login' })}
        </label>
        <div className="mt-1">
          <Input
            id="email"
            name="email"
            type="email"
            autoComplete="email"
            spellCheck={false}
            value={email}
            placeholder={t(($) => $.emailPlaceholder, { ns: 'login' }) as string}
            onValueChange={onEmailChange}
          />
        </div>
        <div className="mt-3">
          <Button
            type="submit"
            loading={loading}
            disabled={!email}
            variant="primary"
            className="w-full"
          >
            {t(($) => $['signup.verifyMail'], { ns: 'login' })}
          </Button>
        </div>
      </div>
    </form>
  )
}
