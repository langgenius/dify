import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { ORPCError } from '@orpc/client'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useEffect, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { focusOnArrival } from '@/app/components/auth-shell/focus-on-arrival'
import { SecretInput } from '@/app/components/base/secret-input'
import useDocumentTitle from '@/hooks/use-document-title'
import { consoleQuery } from '@/service/console'
import { useRequestErrorMessage } from '@/service/use-request-error-message'
import { leaveCompletedSetup } from '../leave-completed-setup'

type InitPasswordFormValues = {
  password: string
}

const isIncorrectPasswordError = (error: Error | null) =>
  error instanceof ORPCError && error.code === 'init_validate_failed'

const InitPasswordPopup = () => {
  const navigate = useNavigate()
  const { t } = useTranslation(['login', 'common'])
  const pageTitle = t(($) => $.adminInitPassword, { ns: 'login' })
  useDocumentTitle(pageTitle)

  const initStatus = useQuery(consoleQuery.init.get.queryOptions({ retry: false }))
  const isInitFinished = initStatus.data?.status === 'finished'
  const validatePassword = useMutation(
    consoleQuery.init.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const isSubmitting = validatePassword.isPending || validatePassword.isSuccess
  const fieldErrors = useMemo(
    () =>
      isIncorrectPasswordError(validatePassword.error)
        ? { password: t(($) => $['error.initPasswordIncorrect'], { ns: 'login' }) }
        : undefined,
    [validatePassword.error, t],
  )
  const hasFormError = validatePassword.isError && !fieldErrors
  const formErrorMessage = useRequestErrorMessage(
    validatePassword.error,
    t(($) => $['api.actionFailed'], { ns: 'common' }),
  )

  const handleSubmit = ({ password }: InitPasswordFormValues) => {
    if (isSubmitting) return
    validatePassword.mutate(
      { body: { password } },
      {
        onSuccess: () => {
          void navigate('/install', { replace: true })
        },
        onError: (error) => leaveCompletedSetup(error, navigate),
      },
    )
  }

  const wasFinishedOnArrival = isInitFinished && !validatePassword.isSuccess
  useEffect(() => {
    if (wasFinishedOnArrival) void navigate('/install', { replace: true })
  }, [wasFinishedOnArrival, navigate])

  return (
    <Form<InitPasswordFormValues>
      className="block min-w-28 sm:mx-12"
      errors={fieldErrors}
      onFormSubmit={handleSubmit}
    >
      <Field
        name="password"
        validate={(value) => (value ? null : t(($) => $['error.passwordEmpty'], { ns: 'login' }))}
        className="mb-4"
      >
        <FieldLabel>{pageTitle}</FieldLabel>
        <SecretInput
          ref={focusOnArrival}
          onValueChange={() => {
            if (validatePassword.isError) validatePassword.reset()
          }}
        />
        <FieldError />
      </Field>
      {hasFormError && (
        <p role="alert" className="mb-4 system-sm-regular text-text-destructive">
          {formErrorMessage}
        </p>
      )}
      <Button type="submit" variant="primary" loading={isSubmitting} className="w-full">
        {t(($) => $.validate, { ns: 'login' })}
      </Button>
    </Form>
  )
}

export default InitPasswordPopup
