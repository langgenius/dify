'use client'
import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'
import {
  PasswordField,
  PasswordFieldGroup,
  PasswordFieldInput,
  PasswordFieldToggle,
} from '@langgenius/dify-ui/password-field'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  navigateAfterWebAppLogin,
  resolveWebAppLoginRedirect,
} from '@/app/(webapp)/webapp-signin/login-redirect'
import { TextLink } from '@/app/components/base/text-link'
import { toast } from '@/app/notifications'
import { reportRequestError } from '@/app/query-error-toast'
import { emailRegex } from '@/config'
import { useWebAppStore } from '@/context/web-app-context'
import Link from '@/next/link'
import { useRouter, useSearchParams } from '@/next/navigation'
import { fetchAccessToken } from '@/service/share'
import { webAppClient } from '@/service/webapp'
import { setWebAppAccessToken, setWebAppPassport } from '@/service/webapp-auth'
import { encryptPassword } from '@/utils/encryption'
import { getClientLoginFallback } from '@/utils/login-redirect'
import { replaceLoginRedirect } from '@/utils/login-redirect.client'
import { basePath } from '@/utils/var'

type MailAndPasswordAuthProps = {
  email: string
  onEmailChange: (email: string) => void
  isEmailSetup: boolean
}

export default function MailAndPasswordAuth({
  email,
  onEmailChange,
  isEmailSetup,
}: MailAndPasswordAuthProps) {
  const { t } = useTranslation(['login'])
  const router = useRouter()
  const searchParams = useSearchParams()
  const [isLoading, setIsLoading] = useState(false)
  const redirectUrl = searchParams.get('redirect_url')
  const embeddedUserId = useWebAppStore((s) => s.embeddedUserId)

  useEffect(() => {
    if (!resolveWebAppLoginRedirect(redirectUrl, window.location.origin))
      replaceLoginRedirect(getClientLoginFallback(), router.replace, basePath)
  }, [redirectUrl, router])

  const handleEmailPasswordLogin = async (email: string, password: string) => {
    if (isLoading) return
    const loginRedirect = resolveWebAppLoginRedirect(redirectUrl, window.location.origin)
    if (!loginRedirect) {
      replaceLoginRedirect(getClientLoginFallback(), router.replace, basePath)
      return
    }
    try {
      setIsLoading(true)
      // Failed logins reject: `authentication_failed` gets its own message, other request errors the server's.
      const res = await webAppClient.login.post({
        body: {
          email,
          password: encryptPassword(password),
        },
      })
      setWebAppAccessToken(res.data.access_token)

      const { access_token } = await fetchAccessToken({
        appCode: loginRedirect.appCode,
        userId: embeddedUserId || undefined,
      })
      setWebAppPassport(loginRedirect.address, access_token, 'authenticated')
      navigateAfterWebAppLogin(loginRedirect, router.replace, basePath)
    } catch (error: unknown) {
      const authenticationError = error as { code?: unknown; message?: unknown }
      if (
        authenticationError.code === 'authentication_failed' &&
        typeof authenticationError.message === 'string'
      )
        toast.error(authenticationError.message)
      else reportRequestError(error)
    } finally {
      setIsLoading(false)
    }
  }

  return (
    <Form<{ email: string; password: string }>
      onFormSubmit={({ email, password }) => {
        void handleEmailPasswordLogin(email, password)
      }}
    >
      <Field
        name="email"
        className="mb-3 block"
        validate={(value) => {
          if (typeof value !== 'string' || !value)
            return t(($) => $['error.emailEmpty'], { ns: 'login' })
          if (!emailRegex.test(value)) return t(($) => $['error.emailInValid'], { ns: 'login' })
          return null
        }}
      >
        <FieldLabel className="my-2 py-0 text-sm leading-5 font-semibold text-text-secondary">
          {t(($) => $.email, { ns: 'login' })}
        </FieldLabel>
        <div className="mt-1">
          <Input
            defaultValue={email}
            onValueChange={onEmailChange}
            id="email"
            type="text"
            inputMode="email"
            autoComplete="username"
            spellCheck={false}
            placeholder={t(($) => $.emailPlaceholder, { ns: 'login' })}
          />
        </div>
        <FieldError />
      </Field>

      <Field
        name="password"
        className="mb-3 block"
        validate={(value) => {
          if (typeof value !== 'string' || !value.trim())
            return t(($) => $['error.passwordEmpty'], { ns: 'login' })
          return null
        }}
      >
        <div className="my-2 flex items-center justify-between">
          <FieldLabel className="py-0 text-sm leading-5 font-semibold text-text-secondary">
            {t(($) => $.password, { ns: 'login' })}
          </FieldLabel>
          {isEmailSetup ? (
            <TextLink
              render={<Link href={`/webapp-reset-password?${searchParams.toString()}`} />}
              className="system-xs-regular"
            >
              {t(($) => $.forget, { ns: 'login' })}
            </TextLink>
          ) : (
            <span className="system-xs-regular text-components-button-secondary-accent-text-disabled">
              {t(($) => $.forget, { ns: 'login' })}
            </span>
          )}
        </div>
        <PasswordField>
          <PasswordFieldGroup className="mt-1">
            <PasswordFieldInput
              id="password"
              autoComplete="current-password"
              placeholder={t(($) => $.passwordPlaceholder, { ns: 'login' })}
            />
            <PasswordFieldToggle aria-label={t(($) => $.showPassword, { ns: 'login' })} />
          </PasswordFieldGroup>
        </PasswordField>
        <FieldError />
      </Field>

      <div className="mb-2">
        <Button type="submit" variant="primary" loading={isLoading} className="w-full">
          {t(($) => $.signBtn, { ns: 'login' })}
        </Button>
      </div>
    </Form>
  )
}
