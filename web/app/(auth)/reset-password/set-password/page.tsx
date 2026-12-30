'use client'
import type { FormActions } from '@langgenius/dify-ui/form'
import { Button, buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Field,
  FieldDescription,
  FieldError,
  FieldLabel,
  FieldValidity,
} from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import {
  PasswordField,
  PasswordFieldGroup,
  PasswordFieldInput,
  PasswordFieldToggle,
} from '@langgenius/dify-ui/password-field'
import { useMutation } from '@tanstack/react-query'
import { useCallback, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getEndUserSignInUrl } from '@/app/(auth)/signin/_utils/end-user-login'
import { validPassword } from '@/config'
import { useCountdown } from '@/hooks/use-countdown'
import useDocumentTitle from '@/hooks/use-document-title'
import Link from '@/next/link'
import { useRouter, useSearchParams } from '@/next/navigation'
import { consoleQuery } from '@/service/console'

const AUTO_REDIRECT_TIME = 5000

type PasswordChangedSuccessProps = {
  redirectHref: string
}

const PasswordChangedSuccess = ({ redirectHref }: PasswordChangedSuccessProps) => {
  const { t } = useTranslation(['login'])
  const router = useRouter()
  const countdown = useCountdown(AUTO_REDIRECT_TIME, () => {
    router.replace(redirectHref)
  })

  return (
    <div className="flex flex-col">
      <div className="mx-auto w-full">
        <div className="mb-3 flex size-14 items-center justify-center rounded-2xl border border-components-panel-border-subtle font-bold shadow-lg">
          <span className="i-ri-checkbox-circle-fill size-6 text-text-success" aria-hidden="true" />
        </div>
        <h1 className="title-4xl-semi-bold text-text-primary">
          {t(($) => $.passwordChangedTip, { ns: 'login' })}
        </h1>
      </div>
      <div className="mx-auto mt-6 w-full">
        <Link
          href={redirectHref}
          replace
          className={cn(buttonVariants({ variant: 'primary' }), 'w-full')}
        >
          {t(($) => $.passwordChanged, { ns: 'login' })} ({Math.round(countdown / 1000)}){' '}
        </Link>
      </div>
    </div>
  )
}

type PasswordFormValues = {
  password: string
  confirmPassword: string
}

const ChangePasswordForm = () => {
  const { t } = useTranslation(['login', 'accountSettings'])
  const searchParams = useSearchParams()
  const token = decodeURIComponent(searchParams.get('token') || '')

  const formActionsRef = useRef<FormActions>(null)
  const confirmPasswordRef = useRef<HTMLInputElement>(null)
  const { isPending: isSubmitting, mutateAsync: resetPassword } = useMutation(
    consoleQuery.forgotPassword.resets.post.mutationOptions(),
  )
  const [showSuccess, setShowSuccess] = useState(false)
  useDocumentTitle(
    showSuccess
      ? t(($) => $.passwordChangedTip, { ns: 'login' })
      : t(($) => $.changePassword, { ns: 'login' }),
  )

  const getSignInUrl = () => {
    const endUserSignIn = getEndUserSignInUrl(searchParams, { afterPasswordReset: true })
    if (endUserSignIn) return endUserSignIn

    if (searchParams.has('invite_token')) {
      const params = new URLSearchParams()
      params.set('token', searchParams.get('invite_token') as string)
      return `/activate?${params.toString()}`
    }

    const redirectUrl = searchParams.get('redirect_url')
    if (redirectUrl) {
      const params = new URLSearchParams()
      params.set('redirect_url', redirectUrl)
      return `/signin?${params.toString()}`
    }

    return '/signin'
  }

  const handleChangePassword = useCallback(
    async (formValues: PasswordFormValues) => {
      if (isSubmitting) return
      try {
        await resetPassword({
          body: {
            token,
            new_password: formValues.password,
            password_confirm: formValues.confirmPassword,
          },
        })
        setShowSuccess(true)
      } catch (error) {
        console.error(error)
      }
    },
    [isSubmitting, resetPassword, token],
  )

  return (
    <>
      {!showSuccess && (
        <div className="flex flex-col">
          <div className="mx-auto w-full">
            <h1 className="title-4xl-semi-bold text-text-primary">
              {t(($) => $.changePassword, { ns: 'login' })}
            </h1>
            <p className="mt-2 body-md-regular text-text-secondary">
              {t(($) => $.changePasswordTip, { ns: 'login' })}
            </p>
          </div>

          <div className="mx-auto mt-6 w-full">
            <Form<PasswordFormValues>
              actionsRef={formActionsRef}
              onFormSubmit={(formValues) => void handleChangePassword(formValues)}
            >
              <Field
                name="password"
                validate={(value) => {
                  const passwordValue = String(value)
                  if (!passwordValue.trim())
                    return t(($) => $['error.passwordEmpty'], { ns: 'login' })
                  return validPassword.test(passwordValue)
                    ? null
                    : t(($) => $['error.passwordInvalid'], { ns: 'login' })
                }}
                className="mb-5"
              >
                <FieldLabel>
                  {t(($) => $['account.newPassword'], { ns: 'accountSettings' })}
                </FieldLabel>
                <PasswordField>
                  <PasswordFieldGroup>
                    <PasswordFieldInput
                      required
                      autoComplete="new-password"
                      onValueChange={() => {
                        if (confirmPasswordRef.current?.value)
                          formActionsRef.current?.validate('confirmPassword')
                      }}
                      placeholder={t(($) => $.passwordPlaceholder, { ns: 'login' })}
                    />
                    <PasswordFieldToggle aria-label={t(($) => $.showPassword, { ns: 'login' })} />
                  </PasswordFieldGroup>
                </PasswordField>
                <FieldValidity>
                  {({ validity }) =>
                    validity.valid !== false ? (
                      <FieldDescription>
                        {t(($) => $['error.passwordInvalid'], { ns: 'login' })}
                      </FieldDescription>
                    ) : null
                  }
                </FieldValidity>
                <FieldValidity>
                  {({ validity }) => (
                    <FieldError>
                      {t(
                        ($) =>
                          $[
                            validity.valueMissing ? 'error.passwordEmpty' : 'error.passwordInvalid'
                          ],
                        { ns: 'login' },
                      )}
                    </FieldError>
                  )}
                </FieldValidity>
              </Field>
              <Field
                name="confirmPassword"
                validate={(value, formValues) => {
                  const confirmationValue = String(value)
                  return !confirmationValue || confirmationValue === formValues.password
                    ? null
                    : t(($) => $['account.notEqual'], { ns: 'accountSettings' })
                }}
                className="mb-5"
              >
                <FieldLabel>
                  {t(($) => $['account.confirmPassword'], { ns: 'accountSettings' })}
                </FieldLabel>
                <PasswordField>
                  <PasswordFieldGroup>
                    <PasswordFieldInput
                      required
                      autoComplete="new-password"
                      ref={confirmPasswordRef}
                      placeholder={t(($) => $.confirmPasswordPlaceholder, { ns: 'login' })}
                    />
                    <PasswordFieldToggle aria-label={t(($) => $.showPassword, { ns: 'login' })} />
                  </PasswordFieldGroup>
                </PasswordField>
                <FieldError>
                  {t(($) => $['account.notEqual'], { ns: 'accountSettings' })}
                </FieldError>
              </Field>
              <Button type="submit" variant="primary" className="w-full" loading={isSubmitting}>
                {t(($) => $.changePasswordBtn, { ns: 'login' })}
              </Button>
            </Form>
          </div>
        </div>
      )}
      {showSuccess && <PasswordChangedSuccess redirectHref={getSignInUrl()} />}
    </>
  )
}

export default ChangePasswordForm
