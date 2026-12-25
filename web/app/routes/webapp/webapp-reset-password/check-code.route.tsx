import { Button } from '@langgenius/dify-ui/button'
import { Input } from '@langgenius/dify-ui/input'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useSearchParams } from 'react-router'
import { useLocale } from '#i18n'
import { focusOnArrival } from '@/app/components/auth-shell/focus-on-arrival'
import Countdown from '@/app/components/signin/countdown'
import { toast } from '@/app/notifications'
import { reportRequestError } from '@/app/query-error-toast'
import useDocumentTitle from '@/hooks/use-document-title'
import { webAppClient } from '@/service/webapp'
import { runWithCleanup } from '@/utils/run-with-cleanup'

export function Component() {
  const { t } = useTranslation(['login'])
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const email = decodeURIComponent(searchParams.get('email') as string)
  const token = decodeURIComponent(searchParams.get('token') as string)
  const [code, setVerifyCode] = useState('')
  const [loading, setIsLoading] = useState(false)
  const locale = useLocale()
  const pageTitle = t(($) => $['checkCode.checkYourEmail'], { ns: 'login' })
  useDocumentTitle(pageTitle)

  const verify = async () => {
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
          setIsLoading(true)
          const ret = await webAppClient.forgotPassword.validity.post({
            body: { email, code, token },
          })
          if (ret.is_valid) {
            const params = new URLSearchParams(searchParams)
            params.set('token', encodeURIComponent(ret.token))
            void navigate(`/webapp-reset-password/set-password?${params.toString()}`)
          }
        } catch (error) {
          reportRequestError(error)
        }
      },
      () => {
        setIsLoading(false)
      },
    )
  }

  const resendCode = async () => {
    try {
      const res = await webAppClient.forgotPassword.post({
        body: { email, language: locale },
      })
      if (res.result === 'success') {
        const params = new URLSearchParams(searchParams)
        params.set('token', encodeURIComponent(res.data))
        void navigate(`/webapp-reset-password/check-code?${params.toString()}`, { replace: true })
      }
    } catch (error) {
      reportRequestError(error)
    }
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="inline-flex size-14 items-center justify-center rounded-2xl border border-components-panel-border-subtle bg-background-default-dodge text-text-accent-light-mode-only shadow-lg">
        <span aria-hidden="true" className="i-ri-mail-send-fill size-6 text-2xl" />
      </div>
      <div className="pt-2 pb-4">
        <h1 className="title-4xl-semi-bold text-text-primary">{pageTitle}</h1>
        <p className="mt-2 body-md-regular text-text-secondary">
          <span>
            {t(($) => $['checkCode.tipsPrefix'], { ns: 'login' })}
            <strong>{email}</strong>
          </span>
          <br />
          {t(($) => $['checkCode.validTime'], { ns: 'login' })}
        </p>
      </div>

      <form action="">
        <input type="text" className="hidden" />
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
          onValueChange={setVerifyCode}
          maxLength={6}
          className="mt-1"
          placeholder={t(($) => $['checkCode.verificationCodePlaceholder'], { ns: 'login' })}
        />
        <Button loading={loading} className="my-3 w-full" variant="primary" onClick={verify}>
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
          <span aria-hidden="true" className="i-ri-arrow-left-line size-3" />
        </span>
        <span className="ms-2 system-xs-regular">{t(($) => $.back, { ns: 'login' })}</span>
      </button>
    </div>
  )
}
