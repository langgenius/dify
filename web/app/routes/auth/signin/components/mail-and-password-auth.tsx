import type { LoginPayload } from '@dify/contracts/api/console/login/types.gen'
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
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { trackEvent } from '@/app/components/base/amplitude/utils'
import { TextLink } from '@/app/components/base/text-link'
import { toast } from '@/app/notifications'
import { emailRegex } from '@/config'
import { consoleQuery } from '@/service/console'
import { encryptPassword } from '@/utils/encryption'
import { replaceLoginRedirect } from '@/utils/login-redirect.client'
import { basePath } from '@/utils/var'
import { isEndUserSignIn } from '../utils/end-user-login'
import { resolvePostLoginRedirect } from '../utils/post-login-redirect'

type MailAndPasswordAuthProps = {
  email: string
  onEmailChange: (email: string) => void
  isInvite: boolean
  isEmailSetup: boolean
  onPostLoginRedirect?: () => void
}

function hasErrorCode(error: unknown, code: string) {
  return typeof error === 'object' && error !== null && 'code' in error && error.code === code
}

export default function MailAndPasswordAuth({
  email,
  onEmailChange,
  isInvite,
  isEmailSetup,
  onPostLoginRedirect,
}: MailAndPasswordAuthProps) {
  const { t } = useTranslation(['login'])
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [searchParams] = useSearchParams()
  const [password, setPassword] = useState('')
  const [isLoading, setIsLoading] = useState(false)
  const { mutateAsync: login } = useMutation(consoleQuery.login.post.mutationOptions())

  const handleEmailPasswordLogin = async () => {
    if (isLoading) return
    try {
      setIsLoading(true)
      const loginData: LoginPayload = {
        email,
        password: encryptPassword(password),
        remember_me: true,
        ...(isEndUserSignIn(searchParams) ? { mode: 'end_user' as const } : {}),
      }
      if (isInvite)
        loginData.invite_token = decodeURIComponent(searchParams.get('invite_token') as string)
      const res = await login({ body: loginData })
      if (res.result === 'success') {
        trackEvent('user_login_success', {
          method: 'email_password',
          is_invite: isInvite,
        })

        if (isInvite) {
          queryClient.removeQueries({ queryKey: consoleQuery.activate.check.get.key() })
          void navigate(`/signin/invite-settings?${searchParams.toString()}`, { replace: true })
        } else if (onPostLoginRedirect) {
          onPostLoginRedirect()
        } else {
          replaceLoginRedirect(resolvePostLoginRedirect(searchParams), navigate, basePath)
        }
      } else {
        toast.error(res.data)
      }
    } catch (error) {
      if (hasErrorCode(error, 'authentication_failed'))
        toast.error(t(($) => $['error.invalidEmailOrPassword'], { ns: 'login' }))
    } finally {
      setIsLoading(false)
    }
  }

  return (
    <Form
      onFormSubmit={() => {
        void handleEmailPasswordLogin()
      }}
    >
      <Field
        name="email"
        disabled={isInvite}
        validate={(value) => {
          const emailValue = String(value)
          return !emailValue || emailRegex.test(emailValue)
            ? null
            : t(($) => $['error.emailInValid'], { ns: 'login' })
        }}
        className="mb-3"
      >
        <FieldLabel>{t(($) => $.email, { ns: 'login' })}</FieldLabel>
        <Input
          value={email}
          onValueChange={onEmailChange}
          disabled={isInvite}
          type="email"
          required
          autoComplete="username"
          spellCheck={false}
          placeholder={t(($) => $.emailPlaceholder, { ns: 'login' })}
        />
        <FieldError>
          {t(($) => $[email ? 'error.emailInValid' : 'error.emailEmpty'], { ns: 'login' })}
        </FieldError>
      </Field>

      <Field name="password" className="relative mb-3">
        <FieldLabel>{t(($) => $.password, { ns: 'login' })}</FieldLabel>
        <PasswordField>
          <PasswordFieldGroup>
            <PasswordFieldInput
              value={password}
              onValueChange={setPassword}
              required
              autoComplete="current-password"
              placeholder={t(($) => $.passwordPlaceholder, { ns: 'login' })}
            />
            <PasswordFieldToggle aria-label={t(($) => $.showPassword, { ns: 'login' })} />
          </PasswordFieldGroup>
        </PasswordField>
        {isEmailSetup ? (
          <TextLink
            render={<Link to={`/reset-password?${searchParams.toString()}`} />}
            className="absolute inset-e-0 top-1 system-xs-regular"
          >
            {t(($) => $.forget, { ns: 'login' })}
          </TextLink>
        ) : (
          <span className="absolute inset-e-0 top-1 system-xs-regular text-components-button-secondary-accent-text-disabled">
            {t(($) => $.forget, { ns: 'login' })}
          </span>
        )}
        <FieldError>
          {t(($) => $[password.trim() ? 'error.passwordInvalid' : 'error.passwordEmpty'], {
            ns: 'login',
          })}
        </FieldError>
      </Field>

      <div className="mb-2">
        <Button type="submit" loading={isLoading} variant="primary" className="w-full">
          {t(($) => $.signBtn, { ns: 'login' })}
        </Button>
      </div>
    </Form>
  )
}
