import type { SubmitEvent } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { Input } from '@langgenius/dify-ui/input'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useSearchParams } from 'react-router'
import { useLocale } from '#i18n'
import { focusOnArrival } from '@/app/components/auth-shell/focus-on-arrival'
import Countdown from '@/app/components/signin/countdown'
import { toast } from '@/app/notifications'
import { reportRequestError } from '@/app/query-error-toast'
import { useWebAppStore } from '@/context/web-app-context'
import { fetchAccessToken } from '@/service/share'
import { webAppClient } from '@/service/webapp'
import { setWebAppAccessToken, setWebAppPassport } from '@/service/webapp-auth'
import { encryptVerificationCode } from '@/utils/encryption'
import { getClientLoginFallback } from '@/utils/login-redirect'
import { replaceLoginRedirect } from '@/utils/login-redirect.client'
import { runWithCleanup } from '@/utils/run-with-cleanup'
import { basePath } from '@/utils/var'
import { navigateAfterWebAppLogin, resolveWebAppLoginRedirect } from './login-redirect'

export function Component() {
  const { t } = useTranslation(['login'])
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const email = decodeURIComponent(searchParams.get('email') as string)
  const token = decodeURIComponent(searchParams.get('token') as string)
  const [code, setCode] = useState('')
  const [loading, setLoading] = useState(false)
  const locale = useLocale()
  const redirectUrl = searchParams.get('redirect_url')
  const embeddedUserId = useWebAppStore((s) => s.embeddedUserId)

  useEffect(() => {
    if (!resolveWebAppLoginRedirect(redirectUrl, window.location.origin))
      replaceLoginRedirect(getClientLoginFallback(), navigate, basePath)
  }, [redirectUrl, navigate])

  const verify = async () => {
    const loginRedirect = resolveWebAppLoginRedirect(redirectUrl, window.location.origin)
    if (!loginRedirect) {
      replaceLoginRedirect(getClientLoginFallback(), navigate, basePath)
      return
    }
    return await runWithCleanup(
      async () => {
        try {
          if (!code.trim()) {
            toast.error(t(($) => $['checkCode.emptyCode'], { ns: 'login' }))
            return
          }
          if (!/\d{6}/.test(code)) {
            toast.error(t(($) => $['checkCode.invalidCode'], { ns: 'login' }))
            return
          }
          setLoading(true)
          const ret = await webAppClient.emailCodeLogin.validity.post({
            body: {
              email,
              code: encryptVerificationCode(code),
              token,
            },
          })
          if (ret.result === 'success') {
            if (ret?.data?.access_token) {
              setWebAppAccessToken(ret.data.access_token)
            }
            const { access_token } = await fetchAccessToken({
              appCode: loginRedirect.appCode,
              userId: embeddedUserId || undefined,
            })
            setWebAppPassport(loginRedirect.address, access_token, 'authenticated')
            navigateAfterWebAppLogin(loginRedirect, navigate, basePath)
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

  const handleSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault()
    verify()
  }

  const resendCode = async () => {
    const loginRedirect = resolveWebAppLoginRedirect(redirectUrl, window.location.origin)
    if (!loginRedirect) {
      replaceLoginRedirect(getClientLoginFallback(), navigate, basePath)
      return
    }
    try {
      const ret = await webAppClient.emailCodeLogin.post({
        body: { email, language: locale },
      })
      if (ret.result === 'success') {
        const params = new URLSearchParams(searchParams)
        params.set('token', encodeURIComponent(ret.data))
        params.set('redirect_url', loginRedirect.target.href)
        void navigate(`/webapp-signin/check-code?${params.toString()}`, { replace: true })
      }
    } catch (error) {
      reportRequestError(error)
    }
  }

  return (
    <div className="flex w-full max-w-100 flex-col gap-3">
      <div className="inline-flex size-14 items-center justify-center rounded-2xl border border-components-panel-border-subtle bg-background-default-dodge shadow-lg">
        <span
          aria-hidden
          className="i-ri-mail-send-fill size-6 text-2xl text-text-accent-light-mode-only"
        />
      </div>
      <div className="pt-2 pb-4">
        <h1 className="title-4xl-semi-bold text-text-primary">
          {t(($) => $['checkCode.checkYourEmail'], { ns: 'login' })}
        </h1>
        <p className="mt-2 body-md-regular text-text-secondary">
          <span>
            {t(($) => $['checkCode.tipsPrefix'], { ns: 'login' })}
            <strong>{email}</strong>
          </span>
          <br />
          {t(($) => $['checkCode.validTime'], { ns: 'login' })}
        </p>
      </div>

      <form onSubmit={handleSubmit}>
        <label htmlFor="code" className="mb-1 system-md-semibold text-text-secondary">
          {t(($) => $['checkCode.verificationCode'], { ns: 'login' })}
        </label>
        <Input
          ref={focusOnArrival}
          id="code"
          name="code"
          inputMode="numeric"
          autoComplete="one-time-code"
          spellCheck={false}
          value={code}
          onValueChange={setCode}
          maxLength={6}
          className="mt-1"
          placeholder={t(($) => $['checkCode.verificationCodePlaceholder'], { ns: 'login' })}
        />
        <Button type="submit" loading={loading} className="my-3 w-full" variant="primary">
          {t(($) => $['checkCode.verify'], { ns: 'login' })}
        </Button>
        <Countdown onResend={resendCode} />
      </form>
      <div className="py-2">
        <div className="h-px bg-linear-to-r from-background-gradient-mask-transparent via-divider-regular to-background-gradient-mask-transparent"></div>
      </div>
      <button
        type="button"
        onClick={() => void navigate(-1)}
        className="flex h-9 appearance-none items-center justify-center text-text-tertiary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
      >
        <span className="inline-block rounded-full p-1">
          <span aria-hidden className="i-ri-arrow-left-line block size-3" />
        </span>
        <span className="ms-2 system-xs-regular">{t(($) => $.back, { ns: 'login' })}</span>
      </button>
    </div>
  )
}
