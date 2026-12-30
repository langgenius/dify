import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'
import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useSearchParams } from 'react-router'
import { useLocale } from '#i18n'
import { focusOnArrival } from '@/app/components/auth-shell/focus-on-arrival'
import Countdown from '@/app/components/signin/countdown'
import { toast } from '@/app/notifications'
import useDocumentTitle from '@/hooks/use-document-title'
import { consoleQuery } from '@/service/console'
import { safeDecodeURIComponent } from '@/utils/safe-decode'

type CheckCodeFormValues = {
  code: string
}

export function Component() {
  const { t } = useTranslation(['login'])
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const email = safeDecodeURIComponent(searchParams.get('email'))
  const [token, setToken] = useState(() => safeDecodeURIComponent(searchParams.get('token')))
  const [loading, setLoading] = useState(false)
  const locale = useLocale()
  const { mutateAsync: submitMail } = useMutation(
    consoleQuery.emailRegister.sendEmail.post.mutationOptions(),
  )
  const { mutateAsync: verifyCode } = useMutation(
    consoleQuery.emailRegister.validity.post.mutationOptions(),
  )
  const pageTitle = t(($) => $['checkCode.checkYourEmail'], { ns: 'login' })
  useDocumentTitle(pageTitle)

  const verify = async (code: string) => {
    if (loading) return
    try {
      setLoading(true)
      const res = await verifyCode({ body: { email, code, token } })
      if (res.is_valid) {
        const params = new URLSearchParams(searchParams)
        params.set('token', encodeURIComponent(res.token))
        void navigate(`/signup/set-password?${params.toString()}`)
      } else {
        toast.error(t(($) => $['checkCode.invalidCode'], { ns: 'login' }))
      }
    } catch (error) {
      console.error(error)
    } finally {
      setLoading(false)
    }
  }

  const resendCode = async () => {
    try {
      const res = await submitMail({ body: { email, language: locale } })
      if (res.result === 'success') {
        const params = new URLSearchParams(searchParams)
        const newToken = res.data
        params.set('token', encodeURIComponent(newToken))
        setToken(newToken)
        void navigate(`/signup/check-code?${params.toString()}`, { replace: true })
      }
    } catch (error) {
      console.error(error)
    }
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="inline-flex size-14 items-center justify-center rounded-2xl border border-components-panel-border-subtle bg-background-default-dodge shadow-lg">
        <span
          className="i-ri-mail-send-fill size-6 text-text-accent-light-mode-only"
          aria-hidden="true"
        />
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

      <Form<CheckCodeFormValues>
        onFormSubmit={({ code }) => {
          void verify(code)
        }}
      >
        <Field name="code">
          <FieldLabel>{t(($) => $['checkCode.verificationCode'], { ns: 'login' })}</FieldLabel>
          <Input
            ref={focusOnArrival}
            maxLength={6}
            inputMode="numeric"
            autoComplete="one-time-code"
            spellCheck={false}
            required
            pattern="[0-9]{6}"
            placeholder={
              t(($) => $['checkCode.verificationCodePlaceholder'], { ns: 'login' }) as string
            }
          />
          <FieldError match="valueMissing">
            {t(($) => $['checkCode.emptyCode'], { ns: 'login' })}
          </FieldError>
          <FieldError match="patternMismatch">
            {t(($) => $['checkCode.invalidCode'], { ns: 'login' })}
          </FieldError>
        </Field>
        <Button type="submit" loading={loading} className="my-3 w-full" variant="primary">
          {t(($) => $['checkCode.verify'], { ns: 'login' })}
        </Button>
        <Countdown onResend={resendCode} />
      </Form>
      <div className="py-2">
        <div className="h-px bg-linear-to-r from-background-gradient-mask-transparent via-divider-regular to-background-gradient-mask-transparent"></div>
      </div>
      <button
        type="button"
        onClick={() => void navigate(-1)}
        className="flex h-9 appearance-none items-center justify-center text-text-tertiary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
      >
        <span className="inline-block rounded-full p-1">
          <span className="i-ri-arrow-left-line size-3" aria-hidden="true" />
        </span>
        <span className="ms-2 system-xs-regular">{t(($) => $.back, { ns: 'login' })}</span>
      </button>
    </div>
  )
}
